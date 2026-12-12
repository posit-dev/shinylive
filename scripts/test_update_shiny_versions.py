"""Run with: python3 -m unittest scripts.test_update_shiny_versions"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import update_shiny_versions as usv


class PythonVersionsTest(unittest.TestCase):
    RELEASES = {
        "1.9": {"release": "v0.10.16", "shiny": "1.9.0", "pyodide": "0.27.7"},
        "1.8": {"release": "v0.10.15", "shiny": "1.8.0", "pyodide": "0.27.7"},
    }

    def test_a_release_is_listed_under_its_minor(self):
        self.assertEqual(usv.bundled_key("1.10.0"), "1.10")
        self.assertEqual(usv.bundled_key("1.10.2"), "1.10")

    def test_a_dev_build_is_listed_under_the_next_minor(self):
        self.assertEqual(usv.bundled_key("1.9.1.dev30"), "1.10")
        self.assertEqual(usv.bundled_key("1.10.0.dev1"), "1.11")

    def test_releases_plus_the_bundled_shiny_newest_first(self):
        self.assertEqual(
            list(usv.python_versions(self.RELEASES, "1.9.1.dev30").items()),
            [("1.10", "1.9.1.dev30"), ("1.9", "1.9.0"), ("1.8", "1.8.0")],
        )

    def test_a_bundled_shiny_a_release_also_ships_is_refused(self):
        # Each shiny version runs on one Pyodide.
        with self.assertRaises(SystemExit) as raised:
            usv.python_versions(self.RELEASES, "1.9.0")
        self.assertIn("v0.10.16", str(raised.exception))


class BundledPythonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.lock = Path(self.tmp.name) / "pyodide-lock.json"
        patch = mock.patch.object(usv, "PYODIDE_LOCK", self.lock)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_major_and_minor_of_the_bundled_pyodide(self):
        self.lock.write_text(json.dumps({"info": {"python": "3.14.2"}}))
        self.assertEqual(usv._bundled_python("3.12"), "3.14")

    def test_keeps_the_current_value_before_pyodide_is_downloaded(self):
        self.assertEqual(usv._bundled_python("3.14"), "3.14")


class ComputeTest(unittest.TestCase):
    def test_drops_an_r_list_left_in_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "shiny_versions.json"
            out.write_text(json.dumps({"python_releases": {}, "r": {"1.14": "1.14.0"}}))
            with mock.patch.object(usv, "OUT", out), mock.patch.object(
                usv, "_bundled_shiny", return_value="1.10.1"
            ), mock.patch.object(usv, "PYODIDE_LOCK", Path(tmp) / "missing.json"):
                computed = usv.compute()
        self.assertNotIn("r", computed)
        self.assertEqual(computed["python"], {"1.10": "1.10.1"})


class CheckFlagTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "shiny_versions.json"
        computed = {"python": {"1.8": "1.8.0"}}
        for patch in (
            mock.patch.object(usv, "OUT", self.out),
            mock.patch.object(usv, "compute", return_value=computed),
            mock.patch("builtins.print"),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def test_check_passes_on_a_current_file_and_does_not_write(self):
        usv.main([])
        before = self.out.read_text()
        self.assertEqual(usv.main(["--check"]), 0)
        self.assertEqual(self.out.read_text(), before)

    def test_check_fails_on_a_stale_file_and_does_not_write(self):
        self.out.write_text("{}\n")
        self.assertEqual(usv.main(["--check"]), 1)
        self.assertEqual(self.out.read_text(), "{}\n")


if __name__ == "__main__":
    unittest.main()
