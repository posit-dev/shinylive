"""Run with: make test-scripts"""

import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from scripts import fetch_shiny_releases as fsr


def _release_dir(root: Path, shiny: str, wheel_bytes: bytes) -> Path:
    """A release's shinylive/pyodide/ folder with a lock, the runtime, a listed
    wheel, an unlisted wheel, and a locally built wheel whose bytes vary."""
    src = root / shiny
    src.mkdir()
    lock = {
        "info": {"version": "0.27.7"},
        "packages": {
            "shiny": {"name": "shiny", "version": shiny, "file_name": f"shiny-{shiny}-py3-none-any.whl"},
            "faicons": {"name": "faicons", "version": "0.2.2", "file_name": "faicons-0.2.2-py3-none-any.whl"},
        },
    }
    (src / "pyodide-lock.json").write_text(json.dumps(lock))
    (src / "pyodide-lock.orig.json").write_text("{}")
    (src / "pyodide.mjs").write_text("loader")
    (src / "python_stdlib.zip").write_bytes(b"stdlib")
    (src / f"shiny-{shiny}-py3-none-any.whl").write_bytes(shiny.encode())
    (src / f"shiny-{shiny}-py3-none-any.whl.metadata").write_text("meta")
    (src / "faicons-0.2.2-py3-none-any.whl").write_bytes(wheel_bytes)
    (src / "old-1.0-py3-none-any.whl").write_bytes(b"unlisted")
    (src / "old-1.0-py3-none-any.whl.metadata").write_text("meta")
    return src


class CopyReleaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.dest = self.root / "pyodide-0.27.7"
        self.dest.mkdir()

    def release(self, tag, shiny):
        return {"release": tag, "shiny": shiny, "pyodide": "0.27.7"}

    def test_copies_the_runtime_and_listed_packages_only(self):
        src = _release_dir(self.root, "1.9.0", b"a")
        fsr.copy_release(src, self.dest, "1.9", self.release("v0.10.16", "1.9.0"))
        self.assertEqual(
            sorted(p.name for p in self.dest.iterdir()),
            [
                "faicons-0.2.2-py3-none-any.whl",
                "pyodide-lock-shiny-1.9.json",
                "pyodide.mjs",
                "python_stdlib.zip",
                "shiny-1.9.0-py3-none-any.whl",
                "shiny-1.9.0-py3-none-any.whl.metadata",
            ],
        )

    def test_releases_share_identical_files(self):
        fsr.copy_release(_release_dir(self.root, "1.9.0", b"a"), self.dest, "1.9", self.release("v0.10.16", "1.9.0"))
        fsr.copy_release(_release_dir(self.root, "1.8.0", b"a"), self.dest, "1.8", self.release("v0.10.15", "1.8.0"))
        lock = json.loads((self.dest / "pyodide-lock-shiny-1.8.json").read_text())
        self.assertEqual(lock["packages"]["faicons"]["file_name"], "faicons-0.2.2-py3-none-any.whl")
        self.assertFalse((self.dest / "v0.10.15").exists())

    def test_a_clashing_file_goes_in_a_release_subfolder(self):
        fsr.copy_release(_release_dir(self.root, "1.9.0", b"a"), self.dest, "1.9", self.release("v0.10.16", "1.9.0"))
        fsr.copy_release(_release_dir(self.root, "1.8.0", b"b"), self.dest, "1.8", self.release("v0.10.15", "1.8.0"))
        lock = json.loads((self.dest / "pyodide-lock-shiny-1.8.json").read_text())
        self.assertEqual(lock["packages"]["faicons"]["file_name"], "v0.10.15/faicons-0.2.2-py3-none-any.whl")
        self.assertEqual((self.dest / "v0.10.15" / "faicons-0.2.2-py3-none-any.whl").read_bytes(), b"b")
        # The first release's copy and lock are untouched.
        self.assertEqual((self.dest / "faicons-0.2.2-py3-none-any.whl").read_bytes(), b"a")
        first = json.loads((self.dest / "pyodide-lock-shiny-1.9.json").read_text())
        self.assertEqual(first["packages"]["faicons"]["file_name"], "faicons-0.2.2-py3-none-any.whl")

    def test_a_release_that_does_not_match_shiny_versions_fails(self):
        src = _release_dir(self.root, "1.9.0", b"a")
        with self.assertRaises(SystemExit) as raised:
            fsr.copy_release(src, self.dest, "1.9", self.release("v0.10.16", "1.9.1"))
        self.assertIn("shiny 1.9.0", str(raised.exception))


class RemoveUnusedArchivesTest(unittest.TestCase):
    def test_keeps_only_the_listed_releases(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            downloads = root / "downloads"
            downloads.mkdir()
            for name in ["shinylive-0.10.16.tar.gz", "shinylive-0.10.1.tar.gz", "pyodide-0.29.0.tar.bz2"]:
                (downloads / name).write_bytes(b"x")
            with (
                unittest.mock.patch.object(fsr, "ROOT", root),
                unittest.mock.patch.object(fsr, "DOWNLOADS", downloads),
            ):
                fsr.remove_unused_archives({"v0.10.16"})
            self.assertEqual(
                sorted(p.name for p in downloads.iterdir()),
                ["pyodide-0.29.0.tar.bz2", "shinylive-0.10.16.tar.gz"],
            )


if __name__ == "__main__":
    unittest.main()
