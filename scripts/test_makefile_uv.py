"""Tests that the Makefile needs uv only for targets that use Python. Run them
with `make test-scripts`."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _path_without_uv() -> str:
    """PATH with every folder that holds a `uv` removed."""
    return os.pathsep.join(
        d for d in os.environ["PATH"].split(os.pathsep) if not (Path(d) / "uv").exists()
    )


def _make(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    # A folder with no venv/, so a Python target has to create one.
    for name in ["package.json", "shiny_versions.json"]:
        shutil.copy(ROOT / name, tmp_path / name)
    return subprocess.run(
        ["make", "-f", str(ROOT / "Makefile"), *args],
        cwd=tmp_path,
        env={**os.environ, "PATH": _path_without_uv()},
        capture_output=True,
        text=True,
    )


def test_a_python_target_stops_when_uv_is_missing(tmp_path: Path) -> None:
    assert shutil.which("uv", path=_path_without_uv()) is None
    result = _make(tmp_path, "venv")
    assert result.returncode != 0
    assert "uv is not installed" in result.stderr
    assert not (tmp_path / "venv").exists()


def test_targets_without_python_run_without_uv(tmp_path: Path) -> None:
    result = _make(tmp_path, "help")
    assert result.returncode == 0, result.stderr
    assert "test-unit" in result.stdout
