"""Tests for scripts/cached_download.sh and the Makefile's ai-* targets. Run
them with `make test-scripts`."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CACHED_DOWNLOAD = ROOT / "scripts" / "cached_download.sh"


def _download(url: str, dest: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(CACHED_DOWNLOAD), url, str(dest)], capture_output=True, text=True
    )


def test_cached_download_fetches_a_missing_file(tmp_path: Path) -> None:
    src = tmp_path / "src.bin"
    src.write_bytes(b"data")
    dest = tmp_path / "cache" / "sub" / "file.bin"
    assert _download(src.as_uri(), dest).returncode == 0
    assert dest.read_bytes() == b"data"


def test_cached_download_reuses_a_file_and_marks_it_used(tmp_path: Path) -> None:
    dest = tmp_path / "file.bin"
    dest.write_bytes(b"cached")
    os.utime(dest, (0, 0))
    # The URL does not exist, so this only passes if it is not fetched.
    assert _download((tmp_path / "missing").as_uri(), dest).returncode == 0
    assert dest.read_bytes() == b"cached"
    assert dest.stat().st_mtime > 0


def test_cached_download_leaves_no_file_when_it_fails(tmp_path: Path) -> None:
    dest = tmp_path / "cache" / "file.bin"
    result = _download((tmp_path / "missing").as_uri(), dest)
    assert result.returncode != 0
    assert list(dest.parent.iterdir()) == []


@pytest.fixture
def worktree(tmp_path: Path) -> Path:
    """A folder to run the Makefile in, with the files it reads at load time."""
    tree = tmp_path / "tree"
    tree.mkdir()
    for name in ["package.json", "shiny_versions.json"]:
        shutil.copy(ROOT / name, tree / name)
    return tree


def _make(tree: Path, cache: Path, *targets: str) -> None:
    subprocess.run(
        ["make", "-f", str(ROOT / "Makefile"), *targets],
        cwd=tree,
        env={**os.environ, "SHARED_DOWNLOAD_DIR": str(cache)},
        check=True,
        capture_output=True,
    )


def test_ai_link_downloads_links_to_the_shared_cache(
    worktree: Path, tmp_path: Path
) -> None:
    cache = tmp_path / "shared"
    (worktree / "downloads").mkdir()
    (worktree / "downloads" / "old.tar.bz2").write_bytes(b"old")

    _make(worktree, cache, "ai-link-downloads")
    link = worktree / "downloads"
    assert link.is_symlink()
    assert link.resolve() == cache.resolve()
    # Files from the worktree's own downloads/ moved into the cache.
    assert (cache / "old.tar.bz2").read_bytes() == b"old"

    # Running it again keeps the link as it is.
    _make(worktree, cache, "ai-link-downloads")
    assert link.is_symlink() and link.resolve() == cache.resolve()
    assert not (cache / "shared").exists()


def test_ai_teardown_keeps_the_shared_cache(worktree: Path, tmp_path: Path) -> None:
    cache = tmp_path / "shared"
    _make(worktree, cache, "ai-link-downloads")
    recent = cache / "recent.whl"
    recent.write_bytes(b"recent")
    old = cache / "pyodide-packages" / "old.whl"
    old.parent.mkdir()
    old.write_bytes(b"old")
    os.utime(old, (0, 0))
    (worktree / "build").mkdir()
    (worktree / "venv").mkdir()

    _make(worktree, cache, "ai-teardown")
    assert not (worktree / "downloads").exists()
    assert not (worktree / "build").exists()
    assert not (worktree / "venv").exists()
    # Only files unused for SHARED_DOWNLOAD_MAX_AGE days leave the cache.
    assert recent.read_bytes() == b"recent"
    assert not old.exists()
