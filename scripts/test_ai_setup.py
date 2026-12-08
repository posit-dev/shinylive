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


def test_unpacking_pyodide_leaves_the_shared_tarball_time_alone(
    worktree: Path, tmp_path: Path
) -> None:
    """Every worktree's build/ is compared with the shared tarball's time, so
    a build in one worktree must not make the others unpack it again."""
    cache = tmp_path / "shared"
    _make(worktree, cache, "ai-link-downloads")
    content = tmp_path / "content"
    (content / "pyodide").mkdir(parents=True)
    (content / "pyodide" / "pyodide.js").write_text("")
    tarball = cache / "pyodide-test.tar.bz2"
    subprocess.run(
        ["tar", "-cjf", str(tarball), "-C", str(content), "pyodide"], check=True
    )
    os.utime(tarball, (0, 0))

    _make(worktree, cache, "PYODIDE_VERSION=test", "build/shinylive/pyodide")
    assert (worktree / "build" / "shinylive" / "pyodide" / "pyodide.js").exists()
    assert tarball.stat().st_mtime == 0


def test_ai_teardown_keeps_the_pyodide_tarball_in_use(
    worktree: Path, tmp_path: Path
) -> None:
    cache = tmp_path / "shared"
    _make(worktree, cache, "ai-link-downloads")
    current = cache / "pyodide-test.tar.bz2"
    older = cache / "pyodide-old.tar.bz2"
    for tarball in [current, older]:
        tarball.write_bytes(b"x")
        os.utime(tarball, (0, 0))

    _make(worktree, cache, "PYODIDE_VERSION=test", "ai-teardown")
    assert current.exists()
    assert not older.exists()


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


def test_ai_link_downloads_when_the_cache_has_the_same_file(
    worktree: Path, tmp_path: Path
) -> None:
    cache = tmp_path / "shared"
    cache.mkdir()
    (cache / "same.tar.bz2").write_bytes(b"cache")
    (worktree / "downloads").mkdir()
    (worktree / "downloads" / "same.tar.bz2").write_bytes(b"worktree")
    (worktree / "downloads" / "new.tar.bz2").write_bytes(b"new")

    _make(worktree, cache, "ai-link-downloads")
    assert (worktree / "downloads").is_symlink()
    assert (cache / "same.tar.bz2").read_bytes() == b"cache"
    assert (cache / "new.tar.bz2").read_bytes() == b"new"


def test_ai_teardown_keeps_the_shared_cache(worktree: Path, tmp_path: Path) -> None:
    cache = tmp_path / "shared"
    _make(worktree, cache, "ai-link-downloads")
    recent = cache / "recent.whl"
    recent.write_bytes(b"recent")
    old = cache / "pyodide-packages" / "old.whl"
    old.parent.mkdir()
    old.write_bytes(b"old")
    os.utime(old, (0, 0))
    # A saved release folder is kept or removed whole, by the folder's time.
    used = cache / "shiny-releases" / "pyodide-0.27.7-aaaa"
    unused = cache / "shiny-releases" / "pyodide-0.27.7-bbbb"
    for folder in [used, unused]:
        folder.mkdir(parents=True)
        (folder / "old-file.whl").write_bytes(b"x")
        os.utime(folder / "old-file.whl", (0, 0))
    os.utime(unused, (0, 0))
    (worktree / "build").mkdir()
    (worktree / "venv").mkdir()

    _make(worktree, cache, "ai-teardown")
    assert not (worktree / "downloads").exists()
    assert not (worktree / "build").exists()
    assert not (worktree / "venv").exists()
    # Only files unused for SHARED_DOWNLOAD_MAX_AGE days leave the cache.
    assert recent.read_bytes() == b"recent"
    assert not old.exists()
    assert (used / "old-file.whl").exists()
    assert not unused.exists()


# ---------------------------------------------------------------------------
# scripts/submodules_from_mirrors.sh
# ---------------------------------------------------------------------------

SUBMODULES_FROM_MIRRORS = ROOT / "scripts" / "submodules_from_mirrors.sh"

# Local file:// submodules are blocked by default since git 2.38.
GIT_ENV = {
    **os.environ,
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "protocol.file.allow",
    "GIT_CONFIG_VALUE_0": "always",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, env=GIT_ENV, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def superproject(tmp_path: Path) -> tuple[Path, Path, str]:
    """A repository with one submodule, `packages/py-dep`, whose upstream has
    two commits and a tag on the first. Returns the superproject, the upstream,
    and the commit the superproject records."""
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    _git(upstream, "init", "-q", "-b", "main")
    (upstream / "a.txt").write_text("1")
    _git(upstream, "add", ".")
    _git(upstream, "commit", "-q", "-m", "one")
    _git(upstream, "tag", "v1.0.0")
    (upstream / "a.txt").write_text("2")
    _git(upstream, "commit", "-q", "-am", "two")
    recorded = _git(upstream, "rev-parse", "HEAD")

    sup = tmp_path / "super"
    sup.mkdir()
    _git(sup, "init", "-q", "-b", "main")
    _git(sup, "submodule", "add", "-q", upstream.as_uri(), "packages/py-dep")
    _git(sup, "commit", "-q", "-m", "add dep")

    work = tmp_path / "work"
    _git(tmp_path, "clone", "-q", str(sup), str(work))
    return work, upstream, recorded


def _run_mirrors(work: Path, mirrors: Path) -> None:
    subprocess.run(
        [str(SUBMODULES_FROM_MIRRORS), str(mirrors)],
        cwd=work,
        env=GIT_ENV,
        check=True,
        capture_output=True,
    )


def test_submodules_check_out_from_a_mirror(
    superproject: tuple[Path, Path, str], tmp_path: Path
) -> None:
    work, _, recorded = superproject
    mirrors = tmp_path / "mirrors"
    _run_mirrors(work, mirrors)

    dep = work / "packages" / "py-dep"
    assert _git(dep, "rev-parse", "HEAD") == recorded
    # Full history and tags, which setuptools_scm needs.
    assert _git(dep, "tag") == "v1.0.0"
    assert _git(dep, "rev-parse", "--is-shallow-repository") == "false"
    # The mirror exists, and the checkout does not depend on it.
    assert (mirrors / "packages_py-dep.git").is_dir()
    alternates = Path(_git(dep, "rev-parse", "--git-path", "objects/info/alternates"))
    if not alternates.is_absolute():
        alternates = dep / alternates
    assert not alternates.exists() or alternates.read_text().strip() == ""


def test_a_second_worktree_updates_the_mirror(
    superproject: tuple[Path, Path, str], tmp_path: Path
) -> None:
    work, upstream, _ = superproject
    mirrors = tmp_path / "mirrors"
    _run_mirrors(work, mirrors)

    # Upstream moves on, and the superproject records the new commit.
    (upstream / "a.txt").write_text("3")
    _git(upstream, "commit", "-q", "-am", "three")
    _git(upstream, "tag", "v1.1.0")
    dep = work / "packages" / "py-dep"
    _git(dep, "fetch", "-q", "origin")
    _git(dep, "checkout", "-q", "origin/main")
    _git(work, "commit", "-q", "-am", "bump dep")
    newer = _git(dep, "rev-parse", "HEAD")

    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(work), str(other))
    # The clone's .gitmodules still points at the same upstream.
    _run_mirrors(other, mirrors)
    assert _git(other / "packages" / "py-dep", "rev-parse", "HEAD") == newer
    assert "v1.1.0" in _git(mirrors / "packages_py-dep.git", "tag")


def test_mirrors_skip_pull_request_refs(
    superproject: tuple[Path, Path, str], tmp_path: Path
) -> None:
    work, upstream, recorded = superproject
    _git(upstream, "update-ref", "refs/pull/1/head", recorded)
    mirrors = tmp_path / "mirrors"
    _run_mirrors(work, mirrors)
    mirror = mirrors / "packages_py-dep.git"
    assert _git(mirror, "for-each-ref", "refs/pull") == ""
    assert _git(mirror, "tag") == "v1.0.0"


def test_mirrors_made_with_clone_mirror_drop_pull_request_refs(
    superproject: tuple[Path, Path, str], tmp_path: Path
) -> None:
    work, upstream, recorded = superproject
    _git(upstream, "update-ref", "refs/pull/1/head", recorded)
    mirrors = tmp_path / "mirrors"
    mirrors.mkdir()
    mirror = mirrors / "packages_py-dep.git"
    _git(tmp_path, "clone", "-q", "--mirror", upstream.as_uri(), str(mirror))
    assert _git(mirror, "for-each-ref", "refs/pull") != ""

    _run_mirrors(work, mirrors)
    assert _git(mirror, "for-each-ref", "refs/pull") == ""
    assert _git(mirror, "config", "--get-all", "remote.origin.fetch").split() == [
        "+refs/heads/*:refs/heads/*",
        "+refs/tags/*:refs/tags/*",
    ]
    assert _git(work / "packages" / "py-dep", "rev-parse", "HEAD") == recorded


def test_a_mirror_made_during_the_clone_is_kept_as_is(
    superproject: tuple[Path, Path, str], tmp_path: Path
) -> None:
    """Another worktree may finish the same mirror while this one clones."""
    work, _, recorded = superproject
    mirrors = tmp_path / "mirrors"
    mirror = mirrors / "packages_py-dep.git"
    # A `git` that, after a clone, makes the mirror as another worktree would.
    shim = tmp_path / "bin"
    shim.mkdir()
    real_git = shutil.which("git")
    (shim / "git").write_text(
        "#!/bin/sh\n"
        f'"{real_git}" "$@" || exit $?\n'
        'if [ "$1" = clone ]; then\n'
        f'  [ -d "{mirror}" ] || "{real_git}" clone -q --bare "$4" "{mirror}"\n'
        "fi\n"
    )
    (shim / "git").chmod(0o755)
    subprocess.run(
        [str(SUBMODULES_FROM_MIRRORS), str(mirrors)],
        cwd=work,
        env={**GIT_ENV, "PATH": f"{shim}{os.pathsep}{os.environ['PATH']}"},
        check=True,
        capture_output=True,
    )
    assert [p.name for p in mirror.glob("*.tmp")] == []
    assert [p.name for p in mirrors.iterdir()] == [mirror.name]
    assert _git(work / "packages" / "py-dep", "rev-parse", "HEAD") == recorded
