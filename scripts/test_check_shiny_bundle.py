"""Run with: python3 -m unittest scripts.test_check_shiny_bundle"""

import json
import tempfile
import unittest
from pathlib import Path

from scripts.check_shiny_bundle import check_python


def write_lock(dir: Path, name: str, packages: dict, python: str = "3.14.2") -> None:
    (dir / name).write_text(json.dumps({"info": {"python": python}, "packages": packages}))


def _shiny_lock(dir: Path, name: str, exact: str, python: str = "3.14.2") -> None:
    dir.mkdir(parents=True, exist_ok=True)
    write_lock(dir, name, {
        "shiny": {"name": "shiny", "version": exact, "file_name": f"shiny-{exact}-py3-none-any.whl", "depends": ["htmltools"]},
        "htmltools": {"name": "htmltools", "version": "0.7.0", "file_name": "htmltools-0.7.0-py3-none-any.whl", "depends": []},
    }, python)
    (dir / f"shiny-{exact}-py3-none-any.whl").write_bytes(b"")
    (dir / "htmltools-0.7.0-py3-none-any.whl").write_bytes(b"")


class CheckPythonTest(unittest.TestCase):
    # The bundled shiny (1.10, a dev build) is in pyodide/; 1.9 and 1.8 come from
    # releases on Pyodide 0.27.7.
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.versions = {
            "python": {"1.10": "1.9.1.dev30", "1.9": "1.9.0", "1.8": "1.8.0"},
            "bundled_python": "3.14",
            "python_releases": {
                "1.9": {"release": "v0.10.16", "shiny": "1.9.0", "pyodide": "0.27.7", "python": "3.12"},
                "1.8": {"release": "v0.10.15", "shiny": "1.8.0", "pyodide": "0.27.7", "python": "3.12"},
            },
        }
        _shiny_lock(self.dir / "pyodide", "pyodide-lock.json", "1.9.1.dev30")
        for minor, exact in [("1.9", "1.9.0"), ("1.8", "1.8.0")]:
            _shiny_lock(self.dir / "pyodide-0.27.7", f"pyodide-lock-shiny-{minor}.json", exact, "3.12.7")
        self.release_lock = self.dir / "pyodide-0.27.7" / "pyodide-lock-shiny-1.8.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_consistent_bundle_has_no_problems(self):
        self.assertEqual(check_python(self.versions, self.dir), [])

    def test_missing_release_lock(self):
        self.release_lock.unlink()
        self.assertEqual(
            check_python(self.versions, self.dir),
            ["pyodide-0.27.7/pyodide-lock-shiny-1.8.json is missing"],
        )

    def test_wrong_shiny_version_in_a_release_lock(self):
        self.versions["python_releases"]["1.8"]["shiny"] = "1.8.1"
        self.assertEqual(
            check_python(self.versions, self.dir),
            ["pyodide-0.27.7/pyodide-lock-shiny-1.8.json: shiny is 1.8.0, shiny_versions.json says 1.8.1"],
        )

    def test_wrong_python_in_a_release_lock(self):
        self.versions["python_releases"]["1.8"]["python"] = "3.13"
        self.assertEqual(
            check_python(self.versions, self.dir),
            ["pyodide-0.27.7/pyodide-lock-shiny-1.8.json: Python is 3.12, shiny_versions.json says 3.13"],
        )

    def test_wrong_bundled_python(self):
        self.versions["bundled_python"] = "3.13"
        self.assertEqual(
            check_python(self.versions, self.dir),
            ["pyodide/pyodide-lock.json: Python is 3.14, shiny_versions.json says 3.13"],
        )

    def test_wrong_bundled_shiny(self):
        self.versions["python"]["1.10"] = "1.9.1.dev31"
        self.assertEqual(
            check_python(self.versions, self.dir),
            ["pyodide/pyodide-lock.json: shiny is 1.9.1.dev30, shiny_versions.json says 1.9.1.dev31"],
        )

    def test_exactly_one_bundled_shiny(self):
        self.versions["python"]["1.11"] = "1.11.0"
        self.assertEqual(
            check_python(self.versions, self.dir),
            ["shiny_versions.json should list one bundled Python shiny, not ['1.10', '1.11']"],
        )

    def test_missing_wheel(self):
        (self.dir / "pyodide-0.27.7" / "htmltools-0.7.0-py3-none-any.whl").unlink()
        problems = check_python(self.versions, self.dir)
        self.assertIn(
            "pyodide-0.27.7/pyodide-lock-shiny-1.8.json: htmltools-0.7.0-py3-none-any.whl is not in pyodide-0.27.7/",
            problems,
        )

    def test_unresolved_dependency(self):
        lock = json.loads(self.release_lock.read_text())
        lock["packages"]["shiny"]["depends"].append("ghost")
        self.release_lock.write_text(json.dumps(lock))
        self.assertIn(
            "pyodide-0.27.7/pyodide-lock-shiny-1.8.json: shiny depends on ghost, which the lock does not list",
            check_python(self.versions, self.dir),
        )

    def test_dependency_names_match_after_normalizing(self):
        # Pyodide's lock says pydantic_core; its key is pydantic-core.
        lock = json.loads(self.release_lock.read_text())
        lock["packages"]["shiny"]["depends"].append("Pydantic_Core")
        lock["packages"]["pydantic-core"] = {"name": "pydantic_core", "version": "2.0", "file_name": "pydantic_core-tests.zip", "depends": []}
        self.release_lock.write_text(json.dumps(lock))
        self.assertEqual(check_python(self.versions, self.dir), [])

    def test_test_tarballs_the_build_excludes_need_not_be_on_disk(self):
        lock = json.loads(self.release_lock.read_text())
        lock["packages"]["htmltools-tests"] = {"name": "htmltools-tests", "version": "0.7.0", "file_name": "htmltools-tests.tar", "depends": ["htmltools"]}
        self.release_lock.write_text(json.dumps(lock))
        self.assertEqual(check_python(self.versions, self.dir), [])

    def test_packages_on_the_cdn_need_not_be_on_disk(self):
        lock = json.loads(self.release_lock.read_text())
        url = "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/numpy-2.0.2-cp312-cp312-pyodide_2024_0_wasm32.whl"
        lock["packages"]["numpy"] = {"name": "numpy", "version": "2.0.2", "file_name": url, "depends": []}
        self.release_lock.write_text(json.dumps(lock))
        self.assertEqual(check_python(self.versions, self.dir), [])

    def test_a_url_for_another_pyodide_is_reported(self):
        lock = json.loads(self.release_lock.read_text())
        url = "https://cdn.jsdelivr.net/pyodide/v0.26.4/full/numpy-2.0.2-cp312-cp312-pyodide_2024_0_wasm32.whl"
        lock["packages"]["numpy"] = {"name": "numpy", "version": "2.0.2", "file_name": url, "depends": []}
        self.release_lock.write_text(json.dumps(lock))
        self.assertEqual(
            check_python(self.versions, self.dir),
            [f"pyodide-0.27.7/pyodide-lock-shiny-1.8.json: {url} is not under https://cdn.jsdelivr.net/pyodide/v0.27.7/full/"],
        )

    def test_the_bundled_lock_may_not_name_urls(self):
        lock_path = self.dir / "pyodide" / "pyodide-lock.json"
        lock = json.loads(lock_path.read_text())
        url = "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/numpy-2.0.2-cp312-cp312-pyodide_2024_0_wasm32.whl"
        lock["packages"]["numpy"] = {"name": "numpy", "version": "2.0.2", "file_name": url, "depends": []}
        lock_path.write_text(json.dumps(lock))
        self.assertEqual(
            check_python(self.versions, self.dir),
            [f"pyodide/pyodide-lock.json: {url} is not under this folder"],
        )


from scripts.check_shiny_bundle import check_r


class CheckRTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.versions = {"1.14": "1.14.0", "1.13": "1.13.0"}
        for minor in self.versions:
            d = self.dir / f"shiny-{minor}"
            d.mkdir()
            (d / "library.data.gz").write_bytes(b"")
            (d / "library.js.metadata").write_bytes(b"")
        (self.dir / "library.data.gz").write_bytes(b"")
        (self.dir / "library.js.metadata").write_bytes(b"")

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_complete_set_has_no_problems(self):
        self.assertEqual(check_r(self.versions, self.dir), [])

    def test_a_missing_metadata_file_is_reported(self):
        (self.dir / "shiny-1.13" / "library.js.metadata").unlink()
        self.assertEqual(check_r(self.versions, self.dir), ["webr/shiny-1.13/library.js.metadata is missing"])

    def test_a_missing_image_directory_reports_both_files(self):
        import shutil
        shutil.rmtree(self.dir / "shiny-1.14")
        self.assertEqual(
            check_r(self.versions, self.dir),
            ["webr/shiny-1.14/library.data.gz is missing", "webr/shiny-1.14/library.js.metadata is missing"],
        )

    def test_the_default_image_must_exist(self):
        (self.dir / "library.data.gz").unlink()
        self.assertEqual(check_r(self.versions, self.dir), ["webr/library.data.gz is missing"])


if __name__ == "__main__":
    unittest.main()
