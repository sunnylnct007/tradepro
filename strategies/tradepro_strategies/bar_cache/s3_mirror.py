"""S3 mirror for the bar cache — the SHARED source of truth across envs.

Design intent (small hedge firm, minimal staff):
  - Market data is environment-INDEPENDENT (IBKR's AAPL daily bar is the same
    for dev + prod), so we harvest ONCE and SHARE — no per-env harvest, no extra
    ops. S3 is the source of truth; the local dir is a fast read-through cache.
  - The harvest is the single WRITER (write-through to S3 after each atomic local
    write). Every env READS from S3 on a local miss (read-through), then caches
    locally so backtests don't re-pull.
  - A MISSING object (404) is a miss and falls back to local. Any OTHER
    download failure (creds, network, a cross-filesystem move) RAISES
    SharedStoreUnreachable: a reader that cannot see the store must not read
    it as empty. 22 Nov 2026 — every download in a Fargate task failed (temp
    file on one filesystem, EFS target on another), the harvester saw an
    empty store, fetched 10 days and wrote those partitions THROUGH to S3 over
    the golden ones. Uploads stay best-effort (a failed upload keeps the local
    write; nothing is lost).

Enable by setting TRADEPRO_BAR_CACHE_S3_BUCKET (+ optional _S3_PREFIX, default
"bar_cache"). Unset → pure local (dev), zero behaviour change. Boto3 resolves
creds the standard way (env / SSO profile / instance role) so the SAME code runs
on a laptop (SSO) and in prod (instance role) with no edits.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

_log = logging.getLogger("tradepro.bar_cache.s3")



def _scoped_conf(key: str) -> Optional[str]:
    """Read one value from ~/.tradepro/credentials, or None."""
    try:
        import json
        return json.loads(
            (Path.home() / ".tradepro" / "credentials").read_text()).get(key)
    except Exception:  # noqa: BLE001 — absent creds is a normal dev state
        return None


def _scoped_mirror_keys() -> tuple[Optional[str], Optional[str]]:
    """The bar-mirror IAM keys from ~/.tradepro/credentials, or (None, None).
    Read-and-write, deliberately WITHOUT s3:DeleteObject."""
    try:
        import json
        creds = json.loads(
            (Path.home() / ".tradepro" / "credentials").read_text())
        return (creds.get("bar-mirror-aws-access-key-id") or None,
                creds.get("bar-mirror-aws-secret-access-key") or None)
    except Exception:  # noqa: BLE001 — absent creds is a normal dev state
        return (None, None)


def _instance_profile_client(region: str):
    """An S3 client signed ONLY by the EC2 instance role, ignoring env keys."""
    import boto3
    import botocore.session
    from botocore.credentials import (
        InstanceMetadataFetcher, InstanceMetadataProvider)
    creds = InstanceMetadataProvider(
        iam_role_fetcher=InstanceMetadataFetcher(timeout=2, num_attempts=2),
    ).load()
    if creds is None:
        raise RuntimeError("instance-profile requested but no instance role is reachable")
    bsess = botocore.session.get_session()
    bsess._credentials = creds  # noqa: SLF001 — refreshable role credentials
    return boto3.Session(botocore_session=bsess, region_name=region).client("s3")


class S3Mirror:
    """Maps a local cache path ↔ an S3 key (same relative layout) and does
    best-effort upload/download. Every method is fail-safe: errors log + return
    a falsey result, never raise into the BarStore."""

    def __init__(self, bucket: str, prefix: str, base_dir: Path) -> None:
        self.bucket = bucket
        self.prefix = (prefix or "").strip("/")
        self.base_dir = Path(base_dir).resolve()
        self._client = None  # lazy — don't pay boto3 import/creds until used

    def _s3(self):
        if self._client is None:
            import boto3  # lazy import: only when S3 is actually configured
            # Credential resolution, in order:
            #   1. boto3's standard chain — env vars, instance role (EC2),
            #      SSO profile. This is what prod uses; nothing to configure.
            #   2. The scoped bar-mirror keys in ~/.tradepro/credentials.
            # (2) exists because the Mac lanes run under launchd with no SSO
            # session — `aws sso login` expires and every daemon would silently
            # lose S3 (22 Aug 2026). The nightly mirror script already reads
            # these keys; the store now shares them so read-through works from
            # a daemon without anyone re-authenticating each morning. The key
            # is deliberately delete-less, so this cannot wipe the backup.
            region = (os.environ.get("AWS_REGION")
                      or os.environ.get("TRADEPRO_AWS_REGION") or "eu-west-2")
            # 0. EXPLICIT instance role (12 Nov 2026). The EC2 containers carry
            #    static SES keys in their env, and boto3's standard chain takes
            #    env keys FIRST — so S3 was asked with the email user's keys
            #    and denied. The API solved the same thing with
            #    BarCache__CredentialSource=instance-profile; this is that
            #    switch for the Python side (the MCP container).
            if (os.environ.get("TRADEPRO_BAR_CACHE_S3_CREDENTIALS") or "").strip().lower() \
                    == "instance-profile":
                self._client = _instance_profile_client(region)
                return self._client
            try:
                client = boto3.client("s3", region_name=region)
                # Force credential resolution NOW so a missing chain falls
                # through to (2) rather than failing on the first real call.
                if client._request_signer._credentials is None:  # noqa: SLF001
                    raise RuntimeError("no credentials in the default chain")
                self._client = client
            except Exception:  # noqa: BLE001 — fall through to scoped keys
                ak, sk = _scoped_mirror_keys()
                if not (ak and sk):
                    raise
                self._client = boto3.client(
                    "s3", region_name=region,
                    aws_access_key_id=ak, aws_secret_access_key=sk)
                _log.info("bar cache S3: using scoped bar-mirror credentials")
        return self._client

    def _key(self, path: Path) -> Optional[str]:
        try:
            rel = Path(path).resolve().relative_to(self.base_dir)
        except ValueError:
            return None  # path outside the cache root — never mirror it
        return f"{self.prefix}/{rel}" if self.prefix else str(rel)

    def upload(self, path: Path) -> bool:
        """Write-through: push a finalized local file to S3. Best-effort."""
        key = self._key(path)
        if key is None or not Path(path).exists():
            return False
        try:
            self._s3().upload_file(str(path), self.bucket, key)
            return True
        except Exception as exc:  # noqa: BLE001 — fail-safe, never crash a write
            _log.warning("S3 upload failed for %s (kept local): %s", key, exc)
            return False

    def refresh_if_newer(self, path: Path) -> bool:
        """Re-download `path` when S3 holds a NEWER object than the local copy.

        The read-through caches a partition forever once it is local. For a
        CLOSED month that is right; for the OPEN month it is wrong: the
        harvester rewrites that partition every session, and a warm mirror
        (the Fargate EFS, 24 Nov 2026) kept the copy it fetched at 07:07 — no
        5-minute bars for the day, and the evening tick would have judged its
        stops on YESTERDAY's close. One HEAD per open partition per read; a
        HEAD that fails leaves the local copy in place and says so."""
        key = self._key(path)
        p = Path(path)
        if key is None or not p.exists():
            return False
        try:
            head = self._s3().head_object(Bucket=self.bucket, Key=key)
        except Exception as exc:  # noqa: BLE001
            code = getattr(getattr(exc, "response", None), "get", lambda *_: None)("Error")
            if not (isinstance(code, dict) and code.get("Code") in ("404", "NoSuchKey")):
                _log.warning("S3 head failed for %s (local copy kept): %s", key, exc)
            return False
        remote = head.get("LastModified")
        if remote is None:
            return False
        import datetime as _dt
        local = _dt.datetime.fromtimestamp(p.stat().st_mtime, tz=_dt.timezone.utc)
        if remote <= local:
            return False
        p.unlink(missing_ok=True)
        return self.download(path)

    def remote_mtime(self, path: Path):
        """LastModified of the S3 object for `path`, or None (absent or
        unreachable). Fail-safe like everything here."""
        key = self._key(path)
        if key is None:
            return None
        try:
            return self._s3().head_object(Bucket=self.bucket, Key=key).get("LastModified")
        except Exception:  # noqa: BLE001 — absent or unreachable: no marker
            return None

    def list_names(self, directory: Path) -> Optional[list[str]]:
        """Names directly under a local cache directory, as S3 holds them.

        The store's own layout is the key space, so this answers "which months
        does S3 hold for SYM/1d" without the caller knowing the layout. Returns
        None when S3 is unreachable or denies the listing, so the caller can
        tell "S3 holds nothing" (an empty list) from "could not ask" (None)."""
        key = self._key(directory)
        if key is None:
            return None
        prefix = key.rstrip("/") + "/"
        names: list[str] = []
        try:
            pages = self._s3().get_paginator("list_objects_v2").paginate(
                Bucket=self.bucket, Prefix=prefix, Delimiter="/")
            for page in pages:
                for obj in page.get("Contents") or []:
                    names.append(obj["Key"][len(prefix):])
                for cp in page.get("CommonPrefixes") or []:
                    names.append(cp["Prefix"][len(prefix):].rstrip("/"))
        except Exception as exc:  # noqa: BLE001 — fail-safe, caller decides
            _log.warning("S3 list failed for %s: %s", prefix, exc)
            return None
        return names

    def download(self, path: Path) -> bool:
        """Read-through: fetch an object into the local cache on a local miss.
        Returns True if the file is now local (downloaded). False = not in S3
        (genuine miss) OR S3 unavailable — caller then treats it as absent."""
        key = self._key(path)
        if key is None:
            return False
        try:
            # Download to a TEMP file first, then create the directory and
            # move. mkdir-before-download left an empty tree behind on every
            # miss (22 Aug 2026: the FX paper lane asking for symbols that
            # aren't in the store re-created the very directories that had
            # just been quarantined, and an empty dir IS a symbol as far as
            # the harvest universe is concerned — `ls us_etf` is the universe).
            import tempfile
            dest = Path(path)
            # The temp file lives in the DESTINATION directory: `replace` is a
            # rename, and a rename across filesystems fails (EXDEV). With the
            # cache on an EFS mount and /tmp on the container, every download
            # failed that way on 22 Nov 2026.
            # ...so on a miss every directory this call created is removed
            # again (see _prune_empty_dirs).
            created = self._mkdir_tracking(dest.parent)
            with tempfile.NamedTemporaryFile(delete=False, dir=dest.parent,
                                             prefix=f".{dest.name}.", suffix=".part") as tmp:
                tmp_path = Path(tmp.name)
            try:
                self._s3().download_file(self.bucket, key, str(tmp_path))
            except Exception:
                tmp_path.unlink(missing_ok=True)
                self._prune_empty_dirs(created)
                raise
            tmp_path.replace(dest)
            return True
        except Exception as exc:  # noqa: BLE001
            # 404 = genuine miss (not yet harvested) → absent, local fallback.
            # Anything else: the store is there and we cannot read it — STOP.
            code = getattr(getattr(exc, "response", None), "get", lambda *_: None)("Error")
            if isinstance(code, dict) and code.get("Code") in ("404", "NoSuchKey"):
                return False
            from .errors import SharedStoreUnreachable
            raise SharedStoreUnreachable(
                error_class="SharedStoreUnreachable", provider="s3", canonical=key,
                message=(f"s3://{self.bucket}/{key}: download failed; refusing to read the "
                         f"shared store as empty: {exc}"),
                expected=None, actual=None, retry_strategy="user_intervention") from exc

    def _mkdir_tracking(self, directory: Path) -> list[Path]:
        """mkdir -p, returning the directories that did not exist before
        (deepest first) so a miss can undo them."""
        created: list[Path] = []
        d = directory
        while not d.exists():  # stops at the first existing ancestor
            created.append(d)
            d = d.parent
        directory.mkdir(parents=True, exist_ok=True)
        return created

    @staticmethod
    def _prune_empty_dirs(created: list[Path]) -> None:
        for d in created:  # deepest first
            try:
                d.rmdir()  # only succeeds when empty
            except OSError:
                return


def mirror_from_env(base_dir: Path) -> Optional[S3Mirror]:
    """Build an S3Mirror from env, or None (pure-local) when unconfigured.
    TRADEPRO_BAR_CACHE_S3_BUCKET is the single switch — set it and the SAME
    code shares the cache; unset and it's local-only (dev)."""
    # Explicit off-switch. Needed because the credentials fallback below
    # would otherwise enable S3 inside unit tests on any machine that has
    # the file — turning offline unit tests into network tests.
    if (os.environ.get("TRADEPRO_BAR_CACHE_S3_DISABLE") or "").strip().lower() \
            in ("1", "true", "yes", "on"):
        return None
    bucket = (os.environ.get("TRADEPRO_BAR_CACHE_S3_BUCKET") or "").strip()
    if not bucket:
        # Fall back to ~/.tradepro/credentials (key: bar-cache-s3-bucket).
        # 22 Aug 2026 — owner ruling "we should read from S3". Configuring it
        # here rather than in 15 launchd plists means every lane picks it up
        # with no per-plist edit and no secret in a plist file; a machine
        # without the credentials file stays purely local, unchanged.
        bucket = (_scoped_conf("bar-cache-s3-bucket") or "").strip()
    if not bucket:
        return None
    prefix = os.environ.get("TRADEPRO_BAR_CACHE_S3_PREFIX", "bar_cache")
    _log.info("bar cache: S3 shared store enabled (s3://%s/%s)", bucket, prefix.strip("/"))
    return S3Mirror(bucket, prefix, base_dir)
