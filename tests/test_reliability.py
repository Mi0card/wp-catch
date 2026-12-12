import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from wp_catch import store
from wp_catch.download import download, verify_archive


class ReliabilityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        config = patch.multiple(store, CONFIG=self.root, STATE=self.root / "watchlist.json")
        config.start()
        self.addCleanup(config.stop)

    def test_backup_recovers_invalid_json_and_invalid_fields(self):
        state = store.load()
        state["plugins"].append(store.plugin("Test"))
        store.save(state)
        for bad in ("{", '{"plugins": 42}', '{"plugins": [{}]}'):
            store.STATE.write_text(bad)
            self.assertEqual(store.load(), state)
        store.STATE.with_suffix(".json.bak").write_text("null")
        with self.assertRaises(ValueError):
            store.load()

    def test_invalid_archive_member_outside_header(self):
        path = self.root / "test.zip"
        with ZipFile(path, "w") as archive:
            archive.writestr("test/main.php", "Plugin Name: Test\nVersion: 1.0")
            archive.writestr("test/content.txt", "original data")
        path.write_bytes(path.read_bytes().replace(b"original data", b"modified data"))
        with self.assertRaises(ValueError):
            verify_archive(path, "test", "1.0")

    def test_unrelated_zip_is_never_replaced(self):
        target = self.root / "test-1.0.zip"
        target.write_bytes(b"existing file")
        row = store.plugin("Test", "test")
        row["latest"] = "1.0"
        for force in (False, True):
            with self.assertRaises(ValueError):
                download(None, row, self.root, "", set(), force=force)
            self.assertEqual(target.read_bytes(), b"existing file")
