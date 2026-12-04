"""Run with: make test-scripts"""

import json
import tempfile
import unittest
import unittest.mock
import zipfile
from pathlib import Path

from scripts import fetch_shiny_releases as fsr


NUMPY = "numpy-2.0.2-cp312-cp312-pyodide_2024_0_wasm32.whl"
SHAPELY = "shapely-2.0.6-cp312-cp312-pyodide_2024_0_wasm32.whl"
CDN = "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/"
# Stock Pyodide's lock: numpy and shapely are the same as the release's, and
# faicons has other bytes than any release's.
STOCK = {
    "packages": {
        "numpy": {"file_name": NUMPY, "sha256": "numpy-sha"},
        "shapely": {"file_name": SHAPELY, "sha256": "shapely-sha"},
        "faicons": {"file_name": "faicons-0.2.2-py3-none-any.whl", "sha256": "stock-sha"},
    }
}


def _wheel(path: Path, names: list[str], content: bytes = b"x") -> None:
    # A fixed date, so two wheels with the same content have the same bytes.
    with zipfile.ZipFile(path, "w") as z:
        for name in names:
            z.writestr(zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0)), content)


def _wheel_content(path: Path) -> bytes:
    with zipfile.ZipFile(path) as z:
        return z.read(z.namelist()[0])


def _release_dir(root: Path, shiny: str, wheel_bytes: bytes) -> Path:
    """A release's shinylive/pyodide/ folder with a lock, the runtime, a listed
    wheel, an unlisted wheel, a locally built wheel whose bytes vary, and two
    stock Pyodide wheels, one with shared libraries in a .libs/ folder."""
    src = root / shiny
    src.mkdir()
    lock = {
        "info": {"version": "0.27.7"},
        "packages": {
            "shiny": {"name": "shiny", "version": shiny, "file_name": f"shiny-{shiny}-py3-none-any.whl", "sha256": "s"},
            "faicons": {"name": "faicons", "version": "0.2.2", "file_name": "faicons-0.2.2-py3-none-any.whl", "sha256": "f"},
            "numpy": {"name": "numpy", "version": "2.0.2", "file_name": NUMPY, "sha256": "numpy-sha"},
            "shapely": {"name": "shapely", "version": "2.0.6", "file_name": SHAPELY, "sha256": "shapely-sha"},
        },
    }
    (src / "pyodide-lock.json").write_text(json.dumps(lock))
    (src / "pyodide-lock.orig.json").write_text("{}")
    (src / "pyodide.mjs").write_text("loader")
    (src / "python_stdlib.zip").write_bytes(b"stdlib")
    (src / f"shiny-{shiny}-py3-none-any.whl").write_bytes(shiny.encode())
    (src / f"shiny-{shiny}-py3-none-any.whl.metadata").write_text("meta")
    _wheel(src / "faicons-0.2.2-py3-none-any.whl", ["faicons/__init__.py"], wheel_bytes)
    (src / "old-1.0-py3-none-any.whl").write_bytes(b"unlisted")
    (src / "old-1.0-py3-none-any.whl.metadata").write_text("meta")
    _wheel(src / NUMPY, ["numpy/__init__.py"])
    (src / f"{NUMPY}.metadata").write_text("meta")
    _wheel(src / SHAPELY, ["shapely/__init__.py", "shapely.libs/libgeos.so"])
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

    def copy(self, src, minor, tag, shiny, stock=STOCK):
        fsr.copy_release(src, self.dest, minor, self.release(tag, shiny), stock)

    def test_copies_the_runtime_and_listed_packages_only(self):
        src = _release_dir(self.root, "1.9.0", b"a")
        self.copy(src, "1.9", "v0.10.16", "1.9.0", stock={"packages": {}})
        self.assertEqual(
            sorted(p.name for p in self.dest.iterdir()),
            [
                "faicons-0.2.2-py3-none-any.whl",
                NUMPY,
                f"{NUMPY}.metadata",
                "pyodide-lock-shiny-1.9.json",
                "pyodide.mjs",
                "python_stdlib.zip",
                SHAPELY,
                "shiny-1.9.0-py3-none-any.whl",
                "shiny-1.9.0-py3-none-any.whl.metadata",
            ],
        )

    def test_stock_packages_come_from_the_cdn(self):
        self.copy(_release_dir(self.root, "1.9.0", b"a"), "1.9", "v0.10.16", "1.9.0")
        lock = json.loads((self.dest / "pyodide-lock-shiny-1.9.json").read_text())
        self.assertEqual(lock["packages"]["numpy"]["file_name"], CDN + NUMPY)
        # Neither the wheel nor its .metadata is copied.
        self.assertFalse((self.dest / NUMPY).exists())
        self.assertFalse((self.dest / f"{NUMPY}.metadata").exists())

    def test_a_package_that_differs_from_stock_is_copied(self):
        self.copy(_release_dir(self.root, "1.9.0", b"a"), "1.9", "v0.10.16", "1.9.0")
        lock = json.loads((self.dest / "pyodide-lock-shiny-1.9.json").read_text())
        self.assertEqual(lock["packages"]["faicons"]["file_name"], "faicons-0.2.2-py3-none-any.whl")
        self.assertEqual(_wheel_content(self.dest / "faicons-0.2.2-py3-none-any.whl"), b"a")

    def test_a_stock_package_with_vendored_libs_is_copied(self):
        self.copy(_release_dir(self.root, "1.9.0", b"a"), "1.9", "v0.10.16", "1.9.0")
        lock = json.loads((self.dest / "pyodide-lock-shiny-1.9.json").read_text())
        self.assertEqual(lock["packages"]["shapely"]["file_name"], SHAPELY)
        self.assertTrue((self.dest / SHAPELY).exists())

    def test_releases_share_identical_files(self):
        self.copy(_release_dir(self.root, "1.9.0", b"a"), "1.9", "v0.10.16", "1.9.0")
        self.copy(_release_dir(self.root, "1.8.0", b"a"), "1.8", "v0.10.15", "1.8.0")
        lock = json.loads((self.dest / "pyodide-lock-shiny-1.8.json").read_text())
        self.assertEqual(lock["packages"]["faicons"]["file_name"], "faicons-0.2.2-py3-none-any.whl")
        self.assertFalse((self.dest / "v0.10.15").exists())

    def test_a_clashing_file_goes_in_a_release_subfolder(self):
        self.copy(_release_dir(self.root, "1.9.0", b"a"), "1.9", "v0.10.16", "1.9.0")
        self.copy(_release_dir(self.root, "1.8.0", b"b"), "1.8", "v0.10.15", "1.8.0")
        lock = json.loads((self.dest / "pyodide-lock-shiny-1.8.json").read_text())
        self.assertEqual(lock["packages"]["faicons"]["file_name"], "v0.10.15/faicons-0.2.2-py3-none-any.whl")
        self.assertEqual(_wheel_content(self.dest / "v0.10.15" / "faicons-0.2.2-py3-none-any.whl"), b"b")
        # The first release's copy and lock are untouched.
        self.assertEqual(_wheel_content(self.dest / "faicons-0.2.2-py3-none-any.whl"), b"a")
        first = json.loads((self.dest / "pyodide-lock-shiny-1.9.json").read_text())
        self.assertEqual(first["packages"]["faicons"]["file_name"], "faicons-0.2.2-py3-none-any.whl")

    def test_a_clashing_wheel_with_vendored_libs_fails(self):
        # Pyodide 0.27 finds a .libs/ folder by the plain file name, so such a
        # wheel cannot move into a <tag>/ subfolder.
        self.copy(_release_dir(self.root, "1.9.0", b"a"), "1.9", "v0.10.16", "1.9.0")
        src = _release_dir(self.root, "1.8.0", b"a")
        _wheel(src / SHAPELY, ["shapely/__init__.py", "shapely.libs/libgeos.so", "other"])
        with self.assertRaises(SystemExit) as raised:
            self.copy(src, "1.8", "v0.10.15", "1.8.0")
        self.assertIn(SHAPELY, str(raised.exception))
        self.assertIn(".libs/", str(raised.exception))

    def test_a_release_that_does_not_match_shiny_versions_fails(self):
        src = _release_dir(self.root, "1.9.0", b"a")
        with self.assertRaises(SystemExit) as raised:
            self.copy(src, "1.9", "v0.10.16", "1.9.1")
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


class RemoveUnusedStockLocksTest(unittest.TestCase):
    def test_keeps_only_the_locks_of_listed_pyodide_versions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            downloads = root / "downloads"
            downloads.mkdir()
            names = [
                "pyodide-lock-0.27.7.json",
                "pyodide-lock-0.26.0.json",
                "pyodide-0.29.0.tar.bz2",
                "shinylive-0.10.16.tar.gz",
            ]
            for name in names:
                (downloads / name).write_bytes(b"x")
            with (
                unittest.mock.patch.object(fsr, "ROOT", root),
                unittest.mock.patch.object(fsr, "DOWNLOADS", downloads),
            ):
                fsr.remove_unused_stock_locks({"0.27.7"})
            self.assertEqual(
                sorted(p.name for p in downloads.iterdir()),
                ["pyodide-0.29.0.tar.bz2", "pyodide-lock-0.27.7.json", "shinylive-0.10.16.tar.gz"],
            )


class CheckStockLockTest(unittest.TestCase):
    def test_accepts_the_right_version(self):
        fsr.check_stock_lock({"info": {"version": "0.27.7"}, "packages": {"a": {}}}, "0.27.7")

    def test_rejects_another_version_or_no_packages(self):
        for lock in [
            {"info": {"version": "0.28.0"}, "packages": {"a": {}}},
            {"info": {"version": "0.27.7"}, "packages": {}},
            {},
        ]:
            with self.assertRaises(SystemExit):
                fsr.check_stock_lock(lock, "0.27.7")

    def test_a_saved_lock_for_another_version_stops_the_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            downloads = Path(tmp)
            (downloads / fsr.stock_lock_name("0.27.7")).write_text(
                json.dumps({"info": {"version": "0.28.0"}, "packages": {"a": {}}})
            )
            with unittest.mock.patch.object(fsr, "DOWNLOADS", downloads):
                with self.assertRaises(SystemExit):
                    fsr._download_stock_lock("0.27.7")


if __name__ == "__main__":
    unittest.main()
