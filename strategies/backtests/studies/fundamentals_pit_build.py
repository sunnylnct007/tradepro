"""Build the point-in-time fundamentals research cache for every company that
has been in the S&P 500 since 2008 (the `rotation_pit_v1` membership list),
and report how much of that list the SEC's files cover.

    python backtests/studies/fundamentals_pit_build.py            # fetch what is missing, then report
    python backtests/studies/fundamentals_pit_build.py --report   # report only

Writes ~/.cache/tradepro/fundamentals_pit_v1/facts.parquet (one row per
reported value of the tags fundamentals_pit reads) and coverage.json. A
research cache on this machine; nothing is written to the golden store.

This is data preparation, not a test: it computes no return and grades no
rule. The test plan is written and committed before any return is looked at.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import rotation_pit_v1 as pit  # noqa: E402

from tradepro_strategies import fundamentals_pit as F  # noqa: E402

CACHE = Path.home() / ".cache" / "tradepro" / "fundamentals_pit_v1"
EXTRA = {"shares_diluted_avg": ("us-gaap", ("WeightedAverageNumberOfDilutedSharesOutstanding",), "shares")}


def trim(sym: str, facts: dict) -> list[dict]:
    rows = []
    for concept, (tax, tags, unit) in (F.FLOWS | F.LEVELS | EXTRA).items():
        block = (facts.get("facts") or {}).get(tax) or {}
        for rank, tag in enumerate(tags):
            for v in ((block.get(tag) or {}).get("units") or {}).get(unit) or []:
                if v.get("end") and v.get("filed") and v.get("val") is not None:
                    rows.append({"sym": sym, "concept": concept, "tag": tag, "rank": rank, "start": v.get("start"),
                                 "end": v["end"], "val": float(v["val"]), "filed": v["filed"], "form": v.get("form")})
    return rows


def fetch_all(symbols: list[str], done: set[str], pause: float = 0.25) -> tuple[list[dict], dict[str, str]]:
    rows, why = [], {}
    for i, s in enumerate(symbols):
        if s in done:
            continue
        try:
            facts, reason = F.fetch(s)
        except Exception as exc:  # noqa: BLE001
            facts, reason = None, f"error: {str(exc)[:80]}"
        if facts is None:
            why[s] = reason or "unknown"
        else:
            rows += trim(s, facts)
        if i % 50 == 0:
            print(f"  {i}/{len(symbols)} · {len(rows)} values · {len(why)} not read", flush=True)
        time.sleep(pause)
    return rows, why


def facts_from_rows(g: pd.DataFrame) -> dict:
    """Rebuild the shape fundamentals_pit.as_of reads, from the cached rows."""
    out: dict = {"facts": {}}
    spec = F.FLOWS | F.LEVELS | EXTRA
    for (concept, tag), h in g.groupby(["concept", "tag"]):
        tax, _, unit = spec[concept]
        out["facts"].setdefault(tax, {})[tag] = {"units": {unit: [
            {k: v for k, v in {"start": r.start, "end": r.end, "val": r.val, "filed": r.filed, "form": r.form}.items()
             if v is not None and v == v} for r in h.itertuples()]}}
    return out


def coverage(df: pd.DataFrame, lists: pd.Series, why: dict[str, str]) -> dict:
    have = set(df["sym"].unique())
    snaps = {s: facts_from_rows(g) for s, g in df.groupby("sym")}
    out = {"built_on": date.today().isoformat(), "companies_with_figures": len(have), "not_read": len(why),
           "not_read_reasons": pd.Series(list(why.values())).str.slice(0, 60).value_counts().to_dict() if why else {},
           "by_year": {}}
    for y in range(2010, date.today().year + 1):
        d = pd.Timestamp(f"{y}-06-30")
        idx = lists.index[lists.index <= d]
        if not len(idx):
            continue
        members = sorted(set(lists.loc[idx[-1]]))
        ok = {"members": len(members), "in_sec_files": 0, "earnings": 0, "sales": 0, "cash_flow": 0, "equity": 0, "shares": 0}
        for m in members:
            if m not in have:
                continue
            ok["in_sec_files"] += 1
            s = F.as_of(snaps[m], d.date())
            if s["stale"]:
                continue
            f = s["figures"]
            ok["earnings"] += "net_income" in f
            ok["sales"] += "revenue" in f
            ok["cash_flow"] += "operating_cash_flow" in f
            ok["equity"] += "equity" in f
            ok["shares"] += "shares" in f
        out["by_year"][y] = ok
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args(argv)
    CACHE.mkdir(parents=True, exist_ok=True)
    lists = pit.membership(False)
    symbols = sorted({t for m in lists[lists.index >= pd.Timestamp("2010-01-01")] for t in m})
    path, why_path = CACHE / "facts.parquet", CACHE / "not_read.json"
    df = pd.read_parquet(path) if path.exists() else pd.DataFrame()
    why = json.loads(why_path.read_text()) if why_path.exists() else {}
    if not a.report:
        done = (set(df["sym"].unique()) if len(df) else set()) | set(why)
        print(f"{len(symbols)} companies in the list since 2010 · {len(done)} already tried")
        rows, new_why = fetch_all(symbols, done)
        if rows:
            df = pd.concat([df, pd.DataFrame(rows)], ignore_index=True)
            df.to_parquet(path, index=False)
        why |= new_why
        why_path.write_text(json.dumps(why, indent=1))
    if not len(df):
        print("no figures cached")
        return 1
    cov = coverage(df, lists, why)
    (CACHE / "coverage.json").write_text(json.dumps(cov, indent=1))
    print(json.dumps(cov, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
