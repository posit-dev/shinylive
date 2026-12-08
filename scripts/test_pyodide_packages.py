"""Tests for scripts/pyodide_packages.py. Run them with `make test-scripts`."""

# pyright: reportPrivateUsage=false

from __future__ import annotations

import hashlib
import io
import json
import os
import urllib.request
from pathlib import Path
from typing import Any, cast

from scripts import pyodide_packages
import pytest


def _write_lock(path: Path, packages: list[str]) -> None:
    path.write_text(json.dumps({"packages": {name: {} for name in packages}}))


def _orig_package_names() -> set[str]:
    return set(pyodide_packages.orig_pyodide_lock()["packages"])


@pytest.fixture
def lock_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, Path]:
    """Pyodide's pyodide-lock.json and the saved pyodide-lock.orig.json, in a temp dir."""
    lock = tmp_path / "pyodide-lock.json"
    monkeypatch.setattr(pyodide_packages, "pyodide_lock_json_file", lock)
    return lock, tmp_path / "pyodide-lock.orig.json"


def test_first_run_saves_a_copy(lock_files: tuple[Path, Path]) -> None:
    lock, orig = lock_files
    _write_lock(lock, ["numpy"])

    assert _orig_package_names() == {"numpy"}
    assert orig.exists()


def test_fresh_lock_replaces_the_saved_copy(lock_files: tuple[Path, Path]) -> None:
    # A newly unpacked Pyodide: its pyodide-lock.json has no shiny in it.
    lock, orig = lock_files
    _write_lock(orig, ["numpy"])
    _write_lock(lock, ["numpy", "pandas"])

    assert _orig_package_names() == {"numpy", "pandas"}


def test_lock_with_shiny_keeps_the_saved_copy(lock_files: tuple[Path, Path]) -> None:
    # A pyodide-lock.json an earlier build already rewrote.
    lock, orig = lock_files
    _write_lock(orig, ["numpy"])
    _write_lock(lock, ["numpy", "shiny"])

    assert _orig_package_names() == {"numpy"}


def test_unreadable_lock_keeps_the_saved_copy(lock_files: tuple[Path, Path]) -> None:
    lock, orig = lock_files
    _write_lock(orig, ["numpy"])
    lock.write_text("{ not json")

    with pytest.raises(json.JSONDecodeError):
        pyodide_packages.orig_pyodide_lock()
    assert set(json.loads(orig.read_text())["packages"]) == {"numpy"}


def test_depends_use_canonical_names() -> None:
    # Pyodide waits on a dependency only when its name matches a lock key, and the
    # keys are canonical names.
    pkg: pyodide_packages.LockfilePackageInfo = {
        "name": "siuba",
        "version": "1.0",
        "filename": "siuba-1.0-py3-none-any.whl",
        "sha256": None,
        "url": None,
        "depends": [
            {"name": "SQLAlchemy", "specs": []},
            {"name": "jupyterlab_widgets", "specs": []},
        ],
        "imports": ["siuba"],
    }

    info = pyodide_packages._lockfile_to_pyodide_package_info(pkg)  # pyright: ignore[reportPrivateUsage]

    assert info["depends"] == ["sqlalchemy", "jupyterlab-widgets"]


def _lock_listing(*file_names: str) -> pyodide_packages.PyodidePackagesFile:
    packages = {name: {"file_name": name} for name in file_names}
    return cast(pyodide_packages.PyodidePackagesFile, {"packages": packages})


def test_unlisted_packages_are_removed(tmp_path: Path) -> None:
    for name in [
        "kept-1.0.whl",
        "kept-1.0.whl.metadata",
        "old-1.0.whl",
        "old-1.0.whl.metadata",
        "libkept-1.0.zip",
        "libold-1.0.zip",
        "python_stdlib.zip",
        "pyodide.asm.wasm",
    ]:
        (tmp_path / name).touch()
    (tmp_path / "pyodide-lock.json").write_text(
        json.dumps(_lock_listing("kept-1.0.whl", "libkept-1.0.zip"))
    )

    pyodide_packages.prune_unlisted_packages(tmp_path)

    # python_stdlib.zip is not in the lock, but Pyodide loads it by name. Files that
    # are not packages, like pyodide.asm.wasm, are never touched.
    assert sorted(f.name for f in tmp_path.iterdir()) == [
        "kept-1.0.whl",
        "kept-1.0.whl.metadata",
        "libkept-1.0.zip",
        "pyodide-lock.json",
        "pyodide.asm.wasm",
        "python_stdlib.zip",
    ]


def test_build_dir_is_never_pruned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Pyodide's replaced wheels must stay in build/, in case the replacement is
    # later dropped.
    monkeypatch.setattr(pyodide_packages, "pyodide_dir", tmp_path)
    (tmp_path / "old-1.0.whl").touch()

    with pytest.raises(SystemExit, match="not the original"):
        pyodide_packages.prune_unlisted_packages(tmp_path)
    assert (tmp_path / "old-1.0.whl").exists()


def test_missing_listed_file_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pyodide_packages, "pyodide_dir", tmp_path)
    (tmp_path / "here-1.0.whl").touch()

    # Test archives are never unpacked, so their absence is fine.
    pyodide_packages._check_listed_files_exist(
        _lock_listing("here-1.0.whl", "numpy-tests.zip")
    )
    with pytest.raises(SystemExit, match="gone-1.0.whl"):
        pyodide_packages._check_listed_files_exist(
            _lock_listing("here-1.0.whl", "gone-1.0.whl")
        )


# ---------------------------------------------------------------------------
# Downloads: the shared cache, timeouts and retries.
# ---------------------------------------------------------------------------


class _FakeResponse(io.BytesIO):
    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


@pytest.fixture
def cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cache_dir = tmp_path / "cache"
    monkeypatch.setattr(pyodide_packages, "download_cache_dir", cache_dir)
    return cache_dir


def _pkg(content: bytes, filename: str = "pkg-1.0-py3-none-any.whl") -> Any:
    return {
        "filename": filename,
        "url": "https://example.invalid/" + filename,
        "sha256": hashlib.sha256(content).hexdigest(),
    }


def test_a_cached_package_is_used_without_the_network(
    cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache.mkdir()
    (cache / "pkg-1.0-py3-none-any.whl").write_bytes(b"wheel")
    os.utime(cache / "pkg-1.0-py3-none-any.whl", (0, 0))

    def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("downloaded a cached file")

    monkeypatch.setattr(urllib.request, "urlopen", no_network)
    path = pyodide_packages._fetch_cached(_pkg(b"wheel"))
    assert path.read_bytes() == b"wheel"
    # Touched, so `make ai-teardown` sees it as recently used.
    assert path.stat().st_mtime > 0


def test_a_missing_or_wrong_cached_package_is_downloaded(
    cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def urlopen(url: str, timeout: float) -> _FakeResponse:
        calls.append(url)
        return _FakeResponse(b"wheel")

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert pyodide_packages._fetch_cached(_pkg(b"wheel")).read_bytes() == b"wheel"

    (cache / "pkg-1.0-py3-none-any.whl").write_bytes(b"corrupt")
    assert pyodide_packages._fetch_cached(_pkg(b"wheel")).read_bytes() == b"wheel"
    assert len(calls) == 2


def test_a_stalled_download_times_out_and_is_retried(
    cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    timeouts: list[float] = []

    def urlopen(url: str, timeout: float) -> _FakeResponse:
        timeouts.append(timeout)
        if len(timeouts) < 3:
            raise TimeoutError("timed out")
        return _FakeResponse(b"wheel")

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    dest = cache / "pkg.whl"
    pyodide_packages._download_to("https://example.invalid/pkg.whl", dest)
    assert dest.read_bytes() == b"wheel"
    assert timeouts == [pyodide_packages.DOWNLOAD_TIMEOUT] * 3


def test_a_failed_download_leaves_no_file(
    cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Broken(_FakeResponse):
        def read(self, *args: Any) -> bytes:
            raise TimeoutError("stalled mid-file")

    monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout: Broken())
    dest = cache / "pkg.whl"
    with pytest.raises(TimeoutError):
        pyodide_packages._download_to("https://example.invalid/pkg.whl", dest)
    assert list(cache.iterdir()) == []


def test_retrieve_packages_copies_from_the_cache(
    tmp_path: Path, cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pkgs = {f"p{i}": _pkg(b"w%d" % i, f"p{i}-1.0-py3-none-any.whl") for i in range(3)}
    lock = tmp_path / "lock.json"
    lock.write_text(json.dumps(pkgs))
    out = tmp_path / "pyodide"
    out.mkdir()
    monkeypatch.setattr(pyodide_packages, "package_lock_file", lock)
    monkeypatch.setattr(pyodide_packages, "pyodide_dir", out)
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda url, timeout: _FakeResponse(
            b"w" + url.rsplit("/p", 1)[1][0].encode()
        ),
    )
    pyodide_packages.retrieve_packages()
    for i in range(3):
        name = f"p{i}-1.0-py3-none-any.whl"
        assert (out / name).read_bytes() == b"w%d" % i
        assert (cache / name).read_bytes() == b"w%d" % i


# ---------------------------------------------------------------------------
# check_packages: bundled versions against PyPI.
# ---------------------------------------------------------------------------


def _lock_with(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, versions: dict[str, tuple[str, str | None]]) -> None:
    lock = {
        name: {"name": name, "version": version, "url": url}
        for name, (version, url) in versions.items()
    }
    path = tmp_path / "lock.json"
    path.write_text(json.dumps(lock))
    monkeypatch.setattr(pyodide_packages, "package_lock_file", path)


def test_check_packages_fails_when_a_shiny_family_package_is_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _lock_with(tmp_path, monkeypatch, {"shinywidgets": ("0.8.2", "https://x/sw.whl")})
    assert not pyodide_packages.check_packages(lambda name: "1.0.0")
    assert "BEHIND" in capsys.readouterr().out


def test_check_packages_lists_other_packages_behind_without_failing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _lock_with(tmp_path, monkeypatch, {"plotly": ("7.1.0", "https://x/plotly.whl")})
    assert pyodide_packages.check_packages(lambda name: "7.2.0")
    out = capsys.readouterr().out
    assert "plotly" in out and "behind" in out


def test_check_packages_compares_a_package_built_from_a_submodule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # A package built locally has no url in the lock.
    _lock_with(tmp_path, monkeypatch, {"htmltools": ("0.6.0", None), "libsass": ("0.23.0", None)})
    assert not pyodide_packages.check_packages(lambda name: "0.7.0")
    out = capsys.readouterr().out
    assert "htmltools" in out and "BEHIND" in out
    assert "libsass" not in out


def test_check_packages_accepts_a_dev_shiny_ahead_of_pypi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The bundled shiny is built locally (url null) from py-shiny main.
    _lock_with(tmp_path, monkeypatch, {"shiny": ("1.9.1.dev30", None)})
    assert pyodide_packages.check_packages(lambda name: "1.9.0")


def test_check_packages_skips_local_builds_other_than_shiny(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # libsass is a Pyodide build that is not on PyPI.
    _lock_with(tmp_path, monkeypatch, {"libsass": ("0.23.0", None)})

    def no_lookup(name: str) -> str:
        raise AssertionError(f"looked up {name}")

    assert pyodide_packages.check_packages(no_lookup)
