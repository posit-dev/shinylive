#!/usr/bin/env python3
"""Copy the Pyodide files of earlier shinylive releases into the site build.

Each shiny version runs on exactly one Pyodide. Older py-shiny versions keep
the Pyodide and packages of the shinylive release that shipped them, listed in
shiny_versions.json's `python_releases` (minor -> release tag, shiny version,
Pyodide version). For each one, this downloads the release's
shinylive-<version>.tar.gz into a temp folder, and copies its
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

Each finished folder is saved in downloads/shiny-releases/, keyed by the
releases it was built from. A build with the same `python_releases` copies it
from there and downloads nothing. `make ai-setup` shares downloads/ across
worktrees. The release archives (about 400 MB each) are not kept: they are only
needed when `python_releases` changes.

Usage: fetch_shiny_releases.py
"""

from __future__ import annotations

import hashlib
import json
import os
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
RESULTS = DOWNLOADS / "shiny-releases"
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


def result_path(folder: str, stamp: str) -> Path:
    """Where the finished folder built from `stamp` is saved."""
    key = hashlib.sha256(stamp.encode()).hexdigest()[:16]
    return RESULTS / f"{folder}-{key}"


def downloads_shared() -> bool:
    """True when downloads/ is the cache `make ai-setup` shares across
    worktrees. Other worktrees, maybe on branches with other releases, use it
    too, so builds do not prune it; `make ai-teardown` removes files by age."""
    return DOWNLOADS.is_symlink()


def remove_archives() -> None:
    """Delete release archives that earlier builds kept in downloads/. The
    finished folders are saved instead."""
    if downloads_shared():
        return
    for old in DOWNLOADS.glob("shinylive-*.tar.gz"):
        print(f"Removing {old.relative_to(ROOT)}")
        old.unlink()


def save_result(dest: Path, saved: Path) -> None:
    """Copy the finished folder `dest` to `saved`, under another name first and
    renamed when complete, so another build never copies a partial folder."""
    saved.parent.mkdir(parents=True, exist_ok=True)
    tmp = saved.with_name(f"{saved.name}.{os.getpid()}.tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(dest, tmp)
    try:
        tmp.rename(saved)
    except OSError:  # another build saved it first
        shutil.rmtree(tmp, ignore_errors=True)


def remove_unused_results(keep: set[Path]) -> None:
    """Delete saved folders that the listed releases no longer use, so a
    downloads/ that only this checkout uses does not keep growing."""
    if downloads_shared() or not RESULTS.is_dir():
        return
    for old in RESULTS.iterdir():
        if old not in keep:
            print(f"Removing {old.relative_to(ROOT)}")
            shutil.rmtree(old, ignore_errors=True)


def remove_unused_stock_locks(pyodide_versions: set[str]) -> None:
    """Delete downloaded stock Pyodide locks that no listed release uses. The
    glob only matches these locks: the Makefile's other downloads are
    pyodide-<version>.tar.bz2 archives."""
    if downloads_shared():
        return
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


def _download(tag: str, into: Path) -> Path:
    version = tag.removeprefix("v")
    dest = into / archive_name(tag)
    url = RELEASE_URL.format(tag=tag, version=version)
    print(f"Downloading {url}")
    with urllib.request.urlopen(url, timeout=600) as response, open(dest, "wb") as f:
        shutil.copyfileobj(response, f)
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
    if dest.exists():
        # Mark it as used, so `make ai-teardown` keeps it.
        os.utime(dest)
    else:
        DOWNLOADS.mkdir(exist_ok=True)
        url = CDN_URL.format(version=pyodide_version) + "pyodide-lock.json"
        print(f"Downloading {url}")
        with urllib.request.urlopen(url, timeout=600) as response:
            data = response.read()
        check_stock_lock(json.loads(data), pyodide_version)
        # A name of its own, since another build may download it too.
        part = dest.with_name(f"{dest.name}.{os.getpid()}.part")
        part.write_bytes(data)
        part.replace(dest)
    lock = json.loads(dest.read_text())
    check_stock_lock(lock, pyodide_version)
    return lock


def check_stock_lock(lock: dict[str, Any], pyodide_version: str) -> None:
    """Stop when a stock lock is not the one asked for, so a wrong file is
    never saved in downloads/ (or the CI cache of it) or used from there.

    Pyodide 0.27's lock names its version in `info.version`. Pyodide 314's
    does not, so for it copy_release compares the lock's other `info` fields
    with the release's lock instead."""
    found = lock.get("info", {}).get("version")
    if found not in (pyodide_version, None) or not lock.get("packages"):
        raise SystemExit(
            f"The stock lock for Pyodide {pyodide_version} has version {found!r}"
            f" and {len(lock.get('packages') or {})} packages"
        )


def lock_pyodide_version(src: Path, lock: dict[str, Any]) -> str | None:
    """The Pyodide version of a release's pyodide/ folder: `info.version` in
    its lock (Pyodide 0.27), or else the `version` in its package.json
    (Pyodide 314, whose lock does not name it)."""
    found = lock.get("info", {}).get("version")
    if found is None and (src / "package.json").is_file():
        found = json.loads((src / "package.json").read_text()).get("version")
    return found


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
    found = (lock_pyodide_version(src, lock), lock["packages"].get("shiny", {}).get("version"))
    expected = (release["pyodide"], release["shiny"])
    if found != expected:
        raise SystemExit(
            f"{release['release']} ships Pyodide {found[0]} and shiny {found[1]}, but "
            f"shiny_versions.json says Pyodide {expected[0]} and shiny {expected[1]}"
        )
    # A stock lock without `info.version` (Pyodide 314) is matched to the
    # release by the rest of `info`: ABI, platform, and Python.
    stock_info = {k: v for k, v in stock.get("info", {}).items() if k != "version"}
    release_info = {k: v for k, v in lock.get("info", {}).items() if k != "version"}
    if stock_info != release_info:
        raise SystemExit(
            f"The stock lock for Pyodide {release['pyodide']} has info {stock_info}, "
            f"but {release['release']}'s lock has {release_info}"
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

    remove_unused_stock_locks({release["pyodide"] for release in releases.values()})

    # Folders for a Pyodide no release uses any more.
    for old in BUILD.glob("pyodide-[0-9]*"):
        if old.name not in by_folder:
            print(f"Removing {old.relative_to(ROOT)}")
            shutil.rmtree(old)
            stamp_path(old.name).unlink(missing_ok=True)

    keep: set[Path] = set()
    for folder, minors in by_folder.items():
        dest = BUILD / folder
        stamp_file = stamp_path(folder)
        stamp = json.dumps({"format": STAMP_FORMAT, "releases": minors}, sort_keys=True)
        saved = result_path(folder, stamp)
        keep.add(saved)
        if dest.is_dir() and stamp_file.exists() and stamp_file.read_text() == stamp:
            print(f"{dest.relative_to(ROOT)} is up to date")
            continue
        shutil.rmtree(dest, ignore_errors=True)
        if saved.is_dir():
            print(f"Copying {dest.relative_to(ROOT)} from {saved}")
            shutil.copytree(saved, dest)
            # Mark it as used, so `make ai-teardown` keeps it.
            os.utime(saved)
            stamp_file.write_text(stamp)
            continue
        dest.mkdir(parents=True)
        stock = _download_stock_lock(next(iter(minors.values()))["pyodide"])
        for minor, release in minors.items():
            print(f"Copying shiny {release['shiny']} from {release['release']} into {folder}/")
            with tempfile.TemporaryDirectory() as tmp:
                # An archive an earlier build kept is used once, then removed.
                kept = DOWNLOADS / archive_name(release["release"])
                tarball = kept if kept.exists() else _download(release["release"], Path(tmp))
                src = _extract_pyodide(tarball, release["release"], Path(tmp))
                copy_release(src, dest, minor, release, stock)
        save_result(dest, saved)
        stamp_file.write_text(stamp)
    remove_archives()
    remove_unused_results(keep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
