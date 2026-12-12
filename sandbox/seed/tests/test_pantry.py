import io
import os
import tempfile
import unittest
from unittest import mock

from pantry import cli, store


class PantryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "pantry.json")

    def run_cli(self, *argv):
        out = io.StringIO()
        code = cli.main(["--file", self.path] + list(argv), out)
        return code, out.getvalue()

    def test_load_missing_file_is_empty(self):
        self.assertEqual(store.load(self.path), {})

    def test_save_then_load(self):
        items = {"rice": {"qty": 2.5, "unit": "kg", "expires": None}}
        store.save(self.path, items)
        self.assertEqual(store.load(self.path), items)

    def test_add_new_item(self):
        items = {}
        store.add(items, "rice", 2, "kg", "2027-01-01")
        self.assertEqual(items["rice"], {"qty": 2, "unit": "kg", "expires": "2027-01-01"})

    def test_add_existing_item_sums_and_keeps_unit(self):
        items = {}
        store.add(items, "rice", 2, "kg")
        store.add(items, "rice", 1)
        self.assertEqual(items["rice"]["qty"], 3)
        self.assertEqual(items["rice"]["unit"], "kg")

    def test_today_override(self):
        with mock.patch.dict(os.environ, {"PANTRY_TODAY": "2026-03-04"}):
            self.assertEqual(store.today().isoformat(), "2026-03-04")

    def test_cli_add_then_list(self):
        self.assertEqual(self.run_cli("add", "rice", "2", "--unit", "kg")[0], 0)
        code, text = self.run_cli("list")
        self.assertEqual(code, 0)
        self.assertIn("rice  2 kg", text)

    def test_list_empty(self):
        self.assertIn("empty", self.run_cli("list")[1])

    def test_list_is_sorted(self):
        self.run_cli("add", "pasta", "1")
        self.run_cli("add", "beans", "1")
        lines = self.run_cli("list")[1].splitlines()
        self.assertTrue(lines[0].startswith("beans"))

    def test_list_marks_expired(self):
        self.run_cli("add", "milk", "1", "--expires", "2026-01-01")
        with mock.patch.dict(os.environ, {"PANTRY_TODAY": "2026-02-01"}):
            self.assertIn("(expired)", self.run_cli("list")[1])
        with mock.patch.dict(os.environ, {"PANTRY_TODAY": "2025-12-31"}):
            self.assertNotIn("(expired)", self.run_cli("list")[1])

    def test_add_rejects_bad_quantity_and_date(self):
        for argv in (["add", "rice", "0"], ["add", "rice", "x"], ["add", "rice", "1", "--expires", "soon"]):
            with self.assertRaises(SystemExit) as caught, mock.patch("sys.stderr", io.StringIO()):
                self.run_cli(*argv)
            self.assertEqual(caught.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
