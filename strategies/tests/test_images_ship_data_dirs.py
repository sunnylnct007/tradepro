"""Every data folder the package reads from beside itself must be in the images.

5 Dec 2026. The live-risk card showed

    market calendar unreadable: [Errno 2] No such file or directory:
    '/var/task/events/market_calendar.json'

because Dockerfile.lambda copied tradepro_strategies/ and universe/ but never
events/. CI was green: the suite runs from the repo, where the folder exists.
Same shape as the httpx miss of 25 Nov (test_image_ships_the_placement_path):
the image build context is not the repo.

The rule: any `Path(__file__).resolve().parents[1] / "<dir>"` in the package
names a folder next to tradepro_strategies/, so each image that ships the
package must COPY it, and the image's CI trigger must watch it (or an edit to
the folder never redeploys).
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "tradepro_strategies"
WF = ROOT.parent / ".github" / "workflows"

# image Dockerfile -> the workflow that builds it
IMAGES = {"Dockerfile.lambda": "aws-lambda-jobs.yml", "Dockerfile.mcp": "aws-build-push.yml"}

_SIBLING = re.compile(r"""Path\(__file__\)\.resolve\(\)\.parents\[1\]\s*/\s*["']([\w.-]+)["']""")


def _sibling_dirs() -> set[str]:
    out = set()
    for f in PKG.rglob("*.py"):
        if f.parent != PKG:
            continue  # parents[1] of a sub-package file is inside the package
        out |= set(_SIBLING.findall(f.read_text(errors="ignore")))
    return out


def test_the_scan_finds_the_known_folders():
    # If this fails the regex rotted, and the test below would pass vacuously.
    assert {"events", "universe"} <= _sibling_dirs()


def test_every_image_copies_every_sibling_data_dir():
    missing = []
    for docker in IMAGES:
        text = (ROOT / docker).read_text()
        for d in sorted(_sibling_dirs()):
            if not re.search(rf"^COPY\s+{re.escape(d)}/?\s", text, re.M):
                missing.append(f"{docker} lacks COPY {d}")
    assert not missing, missing


def test_every_image_build_watches_every_sibling_data_dir():
    missing = []
    for docker, wf in IMAGES.items():
        text = (WF / wf).read_text()
        for d in sorted(_sibling_dirs()):
            if f"'strategies/{d}/**'" not in text:
                missing.append(f"{wf} does not trigger on strategies/{d}/**")
    assert not missing, missing
