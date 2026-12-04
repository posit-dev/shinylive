"""Tests for scripts/pyodide_packages.py. Run them with `make test-scripts`."""

# pyright: reportPrivateUsage=false

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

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


def test_files_listed_by_any_shiny_lock_are_kept(tmp_path: Path) -> None:
    # Each bundled shiny minor has its own lock. A wheel only an older minor's lock
    # lists must stay. pyodide-lock.orig.json lists the replaced stock wheels, which
    # must still go.
    for name in ["shiny-1.9.0.whl", "shiny-1.8.0.whl", "stock-1.0.whl"]:
        (tmp_path / name).touch()
    (tmp_path / "pyodide-lock.json").write_text(
        json.dumps(_lock_listing("shiny-1.9.0.whl"))
    )
    (tmp_path / "pyodide-lock-shiny-1.9.json").write_text(
        json.dumps(_lock_listing("shiny-1.9.0.whl"))
    )
    (tmp_path / "pyodide-lock-shiny-1.8.json").write_text(
        json.dumps(_lock_listing("shiny-1.8.0.whl"))
    )
    (tmp_path / "pyodide-lock.orig.json").write_text(
        json.dumps(_lock_listing("stock-1.0.whl"))
    )

    pyodide_packages.prune_unlisted_packages(tmp_path)

    assert sorted(f.name for f in tmp_path.glob("*.whl")) == [
        "shiny-1.8.0.whl",
        "shiny-1.9.0.whl",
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
