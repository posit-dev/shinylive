#!/usr/bin/env python3
"""Copy the Pyodide files of earlier shinylive releases into the site build.

Each shiny version runs on exactly one Pyodide. Older py-shiny versions keep
the Pyodide and packages of the shinylive release that shipped them, listed in
shiny_versions.json's `python_releases` (minor -> release tag, shiny version,
Pyodide version). For each one, this downloads the release's
shinylive-<version>.tar.gz into downloads/ (once), and copies its
shinylive/pyodide/ files into build/shinylive/pyodide-<pyodide version>/:

- the Pyodide runtime files, shared by every release on that Pyodide;
- the wheels and archives the release's lock lists, except those that are the
  same as stock Pyodide's (same file name and sha256): the lock points those at
  the Pyodide CDN, which keeps the deployed site under GitHub Pages' size limit;
- the release's lock, as pyodide-lock-shiny-<minor>.json.

Releases on the same Pyodide share one folder. When two releases ship one file
name with different content (a locally built wheel), the later one goes in a
<tag>/ subfolder and that release's lock points there. `make dist` leaves these folders
out: the assets release carries one py-shiny.

Usage: fetch_shiny_releases.py
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
VERSIONS = ROOT / "shiny_versions.json"
DOWNLOADS = ROOT / "downloads"
BUILD = ROOT / "build" / "shinylive"
RELEASE_URL = "https://github.com/posit-dev/shinylive/releases/download/{tag}/shinylive-{version}.tar.gz"
CDN_URL = "https://cdn.jsdelivr.net/pyodide/v{version}/full/"
# Raise this when the way a folder is built changes, so existing folders are
# built again.
STAMP_FORMAT = 2
# Files Pyodide loads by name rather than through the lock.
ALWAYS_KEEP = {"python_stdlib.zip"}
RELEASE_LOCKS = {"pyodide-lock.json", "pyodide-lock.orig.json"}


def lock_name(minor: str) -> str:
    return f"pyodide-lock-shiny-{minor}.json"


def folder_name(pyodide_version: str) -> str:
    return f"pyodide-{pyodide_version}"


def archive_name(tag: str) -> str:
    return f"shinylive-{tag.removeprefix('v')}.tar.gz"


def stamp_path(folder: str) -> Path:
    """Records what a folder was built from, so an unchanged list is not copied
    again. It sits next to build/shinylive/, so it is not part of the site."""
    return BUILD.parent / f".shiny-releases-{folder}.json"


def stock_lock_name(pyodide_version: str) -> str:
    return f"pyodide-lock-{pyodide_version}.json"


def remove_unused_archives(tags: set[str]) -> None:
    """Delete downloaded release archives that no listed release uses, so the
    downloads/ folder (and the CI cache of it) does not keep growing."""
    keep = {archive_name(tag) for tag in tags}
    for old in DOWNLOADS.glob("shinylive-*.tar.gz"):
        if old.name not in keep:
            print(f"Removing {old.relative_to(ROOT)}")
            old.unlink()


def remove_unused_stock_locks(pyodide_versions: set[str]) -> None:
    """Delete downloaded stock Pyodide locks that no listed release uses. The
    glob only matches these locks: the Makefile's other downloads are
    pyodide-<version>.tar.bz2 archives."""
    keep = {stock_lock_name(v) for v in pyodide_versions}
    for old in DOWNLOADS.glob("pyodide-lock-*.json"):
        if old.name not in keep:
            print(f"Removing {old.relative_to(ROOT)}")
            old.unlink()


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _download(tag: str) -> Path:
    version = tag.removeprefix("v")
    dest = DOWNLOADS / archive_name(tag)
    if dest.exists():
        return dest
    DOWNLOADS.mkdir(exist_ok=True)
    url = RELEASE_URL.format(tag=tag, version=version)
    print(f"Downloading {url}")
    part = dest.with_suffix(".part")
    with urllib.request.urlopen(url, timeout=600) as response, open(part, "wb") as f:
        shutil.copyfileobj(response, f)
    part.rename(dest)
    return dest


def _extract_pyodide(tarball: Path, tag: str, into: Path) -> Path:
    prefix = f"shinylive-{tag.removeprefix('v')}/shinylive/pyodide/"
    with tarfile.open(tarball) as tar:
        members = [m for m in tar.getmembers() if m.name.startswith(prefix)]
        if not members:
            raise SystemExit(f"{tarball.name} has no {prefix}")
        tar.extractall(into, members=members, filter="data")
    return into / prefix


def _download_stock_lock(pyodide_version: str) -> dict[str, Any]:
    """Stock Pyodide's lock, downloaded into downloads/ once. A saved copy
    (perhaps from the CI cache) is checked again when read."""
    dest = DOWNLOADS / stock_lock_name(pyodide_version)
    if not dest.exists():
        DOWNLOADS.mkdir(exist_ok=True)
        url = CDN_URL.format(version=pyodide_version) + "pyodide-lock.json"
        print(f"Downloading {url}")
        with urllib.request.urlopen(url, timeout=600) as response:
            data = response.read()
        check_stock_lock(json.loads(data), pyodide_version)
        part = dest.with_suffix(".part")
        part.write_bytes(data)
        part.rename(dest)
    lock = json.loads(dest.read_text())
    check_stock_lock(lock, pyodide_version)
    return lock


def check_stock_lock(lock: dict[str, Any], pyodide_version: str) -> None:
    """Stop when a stock lock is not the one asked for, so a wrong file is
    never saved in downloads/ (or the CI cache of it) or used from there."""
    found = lock.get("info", {}).get("version")
    if found != pyodide_version or not lock.get("packages"):
        raise SystemExit(
            f"The stock lock for Pyodide {pyodide_version} has version {found!r}"
            f" and {len(lock.get('packages') or {})} packages"
        )


def _has_vendored_libs(wheel: Path) -> bool:
    """Whether a wheel carries shared libraries in a <name>.libs/ folder.
    Pyodide 0.27 finds those through the lock's file_name, which must then be
    a plain file name, not a URL."""
    if wheel.suffix != ".whl" or not wheel.is_file():
        return False
    with zipfile.ZipFile(wheel) as z:
        return any(n.split("/")[0].endswith(".libs") for n in z.namelist())


def point_stock_packages_at_cdn(
    src: Path, lock: dict[str, Any], stock: dict[str, Any], pyodide_version: str
) -> None:
    """Rewrite the file_name of each package that is the same as stock Pyodide's
    (same file name and sha256) to its URL on the Pyodide CDN, so the site does
    not host it. Pyodide resolves file_name with new URL(file_name, indexURL),
    so an absolute URL loads from the CDN. Wheels with vendored shared
    libraries stay local (see _has_vendored_libs)."""
    cdn = CDN_URL.format(version=pyodide_version)
    for name, pkg in lock["packages"].items():
        theirs = stock["packages"].get(name)
        if (
            theirs is not None
            and theirs["file_name"] == pkg["file_name"]
            and theirs["sha256"] == pkg["sha256"]
            and not _has_vendored_libs(src / pkg["file_name"])
        ):
            pkg["file_name"] = cdn + pkg["file_name"]


def wanted_files(src: Path, lock: dict[str, Any]) -> list[Path]:
    """The files of a release's Pyodide folder that the site needs: everything
    that is not a package, plus the packages the lock lists by a local name
    (not a CDN URL)."""
    listed = {pkg["file_name"] for pkg in lock["packages"].values()} | ALWAYS_KEEP
    keep: list[Path] = []
    for path in sorted(p for p in src.rglob("*") if p.is_file()):
        rel = path.relative_to(src)
        name = rel.name
        if name in RELEASE_LOCKS:
            continue
        package = name.removesuffix(".metadata")
        if package.endswith((".whl", ".zip")) and package not in listed:
            continue
        keep.append(rel)
    return keep


def copy_release(
    src: Path, dest: Path, minor: str, release: dict[str, str], stock: dict[str, Any]
) -> None:
    with open(src / "pyodide-lock.json") as f:
        lock = json.load(f)
    found = (lock["info"].get("version"), lock["packages"].get("shiny", {}).get("version"))
    expected = (release["pyodide"], release["shiny"])
    if found != expected:
        raise SystemExit(
            f"{release['release']} ships Pyodide {found[0]} and shiny {found[1]}, but "
            f"shiny_versions.json says Pyodide {expected[0]} and shiny {expected[1]}"
        )
    point_stock_packages_at_cdn(src, lock, stock, release["pyodide"])
    # A package built locally (shiny, faicons, ...) can have the same file name
    # in two releases but different bytes. The later release then keeps its
    # copy in a <tag>/ subfolder, and its lock points there.
    moved: dict[str, str] = {}
    for rel in wanted_files(src, lock):
        target = dest / rel
        if target.exists() and _sha256(target) != _sha256(src / rel):
            if _has_vendored_libs(src / rel):
                # Pyodide 0.27 looks for the wheel's .libs/ folder by the
                # lock's file_name, which a <tag>/ prefix breaks.
                raise SystemExit(
                    f"{release['release']} ships {rel.name} with other bytes than an "
                    f"earlier release, and it has a .libs/ folder, so it cannot move "
                    f"to {release['release']}/: Pyodide 0.27 would not find its "
                    f"shared libraries"
                )
            target = dest / release["release"] / rel
            moved[rel.name] = f"{release['release']}/{rel.name}"
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / rel, target)
    for pkg in lock["packages"].values():
        if pkg["file_name"] in moved:
            pkg["file_name"] = moved[pkg["file_name"]]
    with open(dest / lock_name(minor), "w") as f:
        json.dump(lock, f)


def main() -> int:
    releases: dict[str, dict[str, str]] = json.loads(VERSIONS.read_text()).get(
        "python_releases", {}
    )
    by_folder: dict[str, dict[str, dict[str, str]]] = {}
    for minor, release in releases.items():
        by_folder.setdefault(folder_name(release["pyodide"]), {})[minor] = release

    remove_unused_archives({release["release"] for release in releases.values()})
    remove_unused_stock_locks({release["pyodide"] for release in releases.values()})

    # Folders for a Pyodide no release uses any more.
    for old in BUILD.glob("pyodide-[0-9]*"):
        if old.name not in by_folder:
            print(f"Removing {old.relative_to(ROOT)}")
            shutil.rmtree(old)
            stamp_path(old.name).unlink(missing_ok=True)

    for folder, minors in by_folder.items():
        dest = BUILD / folder
        stamp_file = stamp_path(folder)
        stamp = json.dumps({"format": STAMP_FORMAT, "releases": minors}, sort_keys=True)
        if dest.is_dir() and stamp_file.exists() and stamp_file.read_text() == stamp:
            print(f"{dest.relative_to(ROOT)} is up to date")
            continue
        shutil.rmtree(dest, ignore_errors=True)
        dest.mkdir(parents=True)
        stock = _download_stock_lock(next(iter(minors.values()))["pyodide"])
        for minor, release in minors.items():
            print(f"Copying shiny {release['shiny']} from {release['release']} into {folder}/")
            tarball = _download(release["release"])
            with tempfile.TemporaryDirectory() as tmp:
                src = _extract_pyodide(tarball, release["release"], Path(tmp))
                copy_release(src, dest, minor, release, stock)
        stamp_file.write_text(stamp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
