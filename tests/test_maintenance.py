import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from wp_catch import catalog, store, windows, worker
from wp_catch import maintenance as m


class Maintenance(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.row = store.plugin("JetEngine", "jet-engine", subfolder="Crocoblock", download_folder=temp.name)
        self.state = dict(folder=temp.name, plugins=[self.row], last_check="", auto_download=False)

    def test_roundtrip(self):
        self.row["latest"] = "1.1"
        data = m.export_list(self.state)
        self.assertNotIn("latest", data)
        roots, rows = m.parse_list(data, True)
        self.assertEqual(rows[0]["download_folder"], str(self.root))
        m.merge(self.state, roots, rows)
        self.assertEqual(self.state["plugins"], [self.row])
        self.assertEqual(m.parse_list(data, False)[1][0]["download_folder"], "")
        obj = json.loads(data)
        obj["plugins"][0]["subfolder"] = "../"
        with self.assertRaises(ValueError):
            m.parse_list(json.dumps(obj), False)

    def test_cleanup(self):
        folder = self.root / "Crocoblock"
        folder.mkdir()
        old, new = (folder / f"jet-engine-{v}.zip" for v in ("1", "2"))
        old.write_bytes(b"old")
        new.write_bytes(b"new")
        self.row.update(downloaded="2", file_id=m.fingerprint(new), older_zips={"1": m.fingerprint(old)})
        self.assertEqual(list(m.cleanup_candidates(self.state)), [old])
        new.unlink()
        self.assertFalse(m.cleanup_candidates(self.state))
        new.write_bytes(b"new")
        self.row.update(file_id=m.fingerprint(new))
        old.write_bytes(b"changed")
        self.assertFalse(m.cleanup_candidates(self.state))

    @patch("wp_catch.windows.subprocess.run")
    def test_task(self, run):
        run.return_value.returncode = 0
        windows.task("enable", 12)
        self.assertEqual(run.call_args.kwargs["env"]["WPC_HOURS"], "12")

    def test_notify_once(self):
        from contextlib import nullcontext

        with (
            patch.object(store, "lock", nullcontext),
            patch.object(store, "load", return_value=self.state),
            patch.object(store, "save"),
            patch.object(worker, "Session") as session,
            patch.object(
                worker, "fetch_catalog", return_value=[catalog.Listing("JetEngine", "2.0", "https://gpldl.com/d")]
            ),
            patch.object(worker, "notify") as notify,
        ):
            session.return_value.signed_in = False
            worker.check(scheduled=True)
            worker.check(scheduled=True)
            notify.assert_called_once()
