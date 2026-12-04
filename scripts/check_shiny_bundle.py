#!/usr/bin/env python3
"""Check that the built bundle agrees with shiny_versions.json.

Python: the bundled shiny is in pyodide/pyodide-lock.json, and each shiny in
`python_releases` is in pyodide-<pyodide>/pyodide-lock-shiny-<minor>.json. For
each lock: its shiny entry is the listed exact version, every dependency it
names is in it, and every wheel it names is on disk (apart from the test
tarballs the build excludes, and the stock Pyodide packages a release lock
names by their CDN URL). R, checked when run with --r: every
bundled minor has both image files under webr/shiny-<minor>/, and the default
image files exist in webr/.

Deliberately stdlib-only, like scripts/check_examples_index.mjs.
"""

from __future__ import annotations

import json
import re
import sys
from fnmatch import fnmatch
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build" / "shinylive"

# The Makefile leaves Pyodide's test archives out (`*test*.tar` in Pyodide
# 0.27, `*-tests.zip` since), so their lock entries have no file on disk by
# design.
EXCLUDED_FILES = ("*test*.tar", "*-tests.zip")

# Where a release lock points its stock Pyodide packages; keep in sync with
# CDN_URL in scripts/fetch_shiny_releases.py.
CDN_URL = "https://cdn.jsdelivr.net/pyodide/v{version}/full/"


def _normalize(name: str) -> str:
    # PEP 503. Pyodide's own lock spells some dependencies with underscores or
    # dots (pydantic_core, ruamel.yaml) while its keys use dashes, and Pyodide
    # normalizes both when it looks a package up.
    return re.sub(r"[-_.]+", "-", name).lower()


def _load(path: Path) -> dict:
    with open(path) as f:
        return json.load(f)


def _check_lock(
    name: str, path: Path, exact: str, python: str | None, cdn: str | None = None
) -> list[str]:
    """The lock exists, its Python is `python` (major.minor), its shiny is
    `exact`, every dependency it names is in it, and every file it names is
    next to it or, when `cdn` is given, under that URL."""
    if not path.exists():
        return [f"{name} is missing"]
    problems: list[str] = []
    lock = _load(path)
    found = ".".join(lock["info"]["python"].split(".")[:2])
    if found != python:
        problems.append(f"{name}: Python is {found}, shiny_versions.json says {python}")
    packages = lock["packages"]
    shiny = packages.get("shiny")
    if shiny is None:
        problems.append(f"{name}: no shiny entry")
    elif shiny["version"] != exact:
        problems.append(f"{name}: shiny is {shiny['version']}, shiny_versions.json says {exact}")
    names = {_normalize(key) for key in packages}
    for pkg in packages.values():
        for dep in pkg["depends"]:
            if _normalize(dep) not in names:
                problems.append(f"{name}: {pkg['name']} depends on {dep}, which the lock does not list")
        if any(fnmatch(pkg["file_name"], pattern) for pattern in EXCLUDED_FILES):
            continue
        # Stock Pyodide packages of an earlier release load from the CDN
        # (scripts/fetch_shiny_releases.py).
        if cdn is not None and pkg["file_name"].startswith(cdn):
            continue
        if "://" in pkg["file_name"]:
            problems.append(f"{name}: {pkg['file_name']} is not under {cdn or 'this folder'}")
            continue
        if not (path.parent / pkg["file_name"]).exists():
            problems.append(f"{name}: {pkg['file_name']} is not in {path.parent.name}/")
    return problems


def check_python(versions: dict, build_dir: Path) -> list[str]:
    """The bundled shiny is in pyodide/pyodide-lock.json; each release's shiny
    is in pyodide-<pyodide>/pyodide-lock-shiny-<minor>.json."""
    releases: dict[str, dict[str, str]] = versions.get("python_releases", {})
    bundled = [m for m in versions["python"] if m not in releases]
    if len(bundled) != 1:
        return [f"shiny_versions.json should list one bundled Python shiny, not {bundled}"]
    problems = _check_lock(
        "pyodide/pyodide-lock.json",
        build_dir / "pyodide" / "pyodide-lock.json",
        versions["python"][bundled[0]],
        versions.get("bundled_python"),
    )
    for minor, release in releases.items():
        folder = f"pyodide-{release['pyodide']}"
        name = f"pyodide-lock-shiny-{minor}.json"
        problems += _check_lock(
            f"{folder}/{name}",
            build_dir / folder / name,
            release["shiny"],
            release.get("python"),
            CDN_URL.format(version=release["pyodide"]),
        )
    return problems


IMAGE_FILES = ("library.data.gz", "library.js.metadata")


def check_r(versions: dict[str, str], webr_dir: Path) -> list[str]:
    problems: list[str] = []
    for minor in versions:
        for file in IMAGE_FILES:
            if not (webr_dir / f"shiny-{minor}" / file).exists():
                problems.append(f"webr/shiny-{minor}/{file} is missing")
    for file in IMAGE_FILES:
        if not (webr_dir / file).exists():
            problems.append(f"webr/{file} is missing")
    return problems

def main(argv: list[str]) -> int:
    versions = _load(ROOT / "shiny_versions.json")
    problems = check_python(versions, BUILD)
    if "--r" in argv:
        problems += check_r(versions["r"], BUILD / "webr")
    for problem in problems:
        print(f"✖ {problem}", file=sys.stderr)
    if problems:
        print(f"{len(problems)} problem(s) in the shiny bundle", file=sys.stderr)
        return 1
    print("shiny bundle OK")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
