#!/usr/bin/env python3
"""Compute shiny_versions.json.

R: the newest patch release of each of the last WINDOW minor versions of shiny
on CRAN.

Python: each shiny version runs on exactly one Pyodide. Older versions come
from earlier shinylive releases, listed by hand in `python_releases` (minor ->
release tag, shiny version, Pyodide version). The site build copies their
Pyodide files in. The shiny that this build bundles (from the packages/py-shiny
submodule, read from shinylive_lock.json) is added as one more entry. A dev
version such as 1.9.1.dev12 is listed under the next minor (1.10), because it
is the next release in the making. `bundled_python` is the Python of the
bundled Pyodide, read from build/shinylive/pyodide/pyodide-lock.json; each
release entry names its own Python.

Usage:
  update_shiny_versions.py           # rewrite shiny_versions.json
  update_shiny_versions.py --check   # exit 1 if shiny_versions.json is stale
  update_shiny_versions.py --python  # only refresh the Python entries; no network

Deliberately stdlib-only so CI can run it from a bare checkout.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from pathlib import Path

WINDOW = 5
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "shiny_versions.json"
LOCK = ROOT / "shinylive_lock.json"
PYODIDE_LOCK = ROOT / "build" / "shinylive" / "pyodide" / "pyodide-lock.json"

# Release versions only: dev builds (1.2.0.9000) and pre-releases (1.3.0rc1)
# are never bundled.
PYPI_RELEASE = re.compile(r"^\d+\.\d+\.\d+$")
# CRAN also publishes four-part patch releases (1.8.1.1). CRAN never accepts a
# .9000 dev version, so every version in its timeline is a release.
CRAN_RELEASE = re.compile(r"^\d+\.\d+\.\d+(\.\d+)?$")


def _fetch_json(url: str) -> dict:
    # crandb.r-pkg.org sits behind Cloudflare, which answers the default
    # Python-urllib User-Agent with 403 (error 1010).
    request = urllib.request.Request(
        url, headers={"User-Agent": "shinylive-update-shiny-versions"}
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def cran_versions() -> list[str]:
    data = _fetch_json("https://crandb.r-pkg.org/shiny/all")
    return list(data["timeline"])


def window(
    versions: list[str], n: int = WINDOW, release: re.Pattern[str] = PYPI_RELEASE
) -> dict[str, str]:
    """Map the last `n` minor versions to their newest patch, newest first.
    Only versions that match `release` count."""
    newest: dict[tuple[int, ...], tuple[int, ...]] = {}
    for version in versions:
        if not release.match(version):
            continue
        parts = tuple(int(x) for x in version.split("."))
        key = parts[:2]
        # Tuples compare element by element, so 1.8.1.1 sorts above 1.8.1.
        if key not in newest or parts > newest[key]:
            newest[key] = parts
    keys = sorted(newest, reverse=True)[:n]
    return {f"{k[0]}.{k[1]}": ".".join(str(x) for x in newest[k]) for k in keys}


def bundled_key(version: str) -> str:
    """The minor a bundled shiny version is listed under. 1.9.0 -> 1.9; a dev
    version is the next release in the making, so 1.9.1.dev12 -> 1.10."""
    major, minor = (int(x) for x in version.split(".")[:2])
    if ".dev" in version:
        minor += 1
    return f"{major}.{minor}"


def python_versions(
    releases: dict[str, dict[str, str]], bundled: str
) -> dict[str, str]:
    """minor -> exact, newest first: the releases plus the bundled shiny."""
    key = bundled_key(bundled)
    if key in releases:
        raise SystemExit(
            f"The bundled shiny {bundled} is listed as {key}, which python_releases "
            f"already gives to shinylive {releases[key]['release']}. Each shiny "
            "version runs on one Pyodide; remove one of them."
        )
    versions = {m: r["shiny"] for m, r in releases.items()} | {key: bundled}
    keys = sorted(versions, key=lambda m: tuple(int(x) for x in m.split(".")), reverse=True)
    return {m: versions[m] for m in keys}


def _bundled_shiny() -> str:
    with open(LOCK) as f:
        return json.load(f)["shiny"]["version"]


def python_minor(version: str) -> str:
    """3.14.2 -> 3.14"""
    return ".".join(version.split(".")[:2])


def _bundled_python(current: str | None) -> str | None:
    """The Python of the bundled Pyodide. Before `make all` has downloaded
    Pyodide, the value already in shiny_versions.json stays."""
    if not PYODIDE_LOCK.exists():
        return current
    with open(PYODIDE_LOCK) as f:
        return python_minor(json.load(f)["info"]["python"])


def compute(python_only: bool = False) -> dict:
    current = json.loads(OUT.read_text()) if OUT.exists() else {}
    releases = current.get("python_releases", {})
    return {
        "python": python_versions(releases, _bundled_shiny()),
        "bundled_python": _bundled_python(current.get("bundled_python")),
        "python_releases": releases,
        "r": current.get("r", {})
        if python_only
        else window(cran_versions(), release=CRAN_RELEASE),
    }


def main(argv: list[str]) -> int:
    computed = compute(python_only="--python" in argv)
    text = json.dumps(computed, indent=2) + "\n"
    current = OUT.read_text() if OUT.exists() else ""
    if "--check" in argv:
        if current == text:
            print(f"{OUT.name} is up to date")
            return 0
        print(f"{OUT.name} is stale; run scripts/update_shiny_versions.py", file=sys.stderr)
        return 1
    OUT.write_text(text)
    print("unchanged" if current == text else "updated", OUT.name)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
