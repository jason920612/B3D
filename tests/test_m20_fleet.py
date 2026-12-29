"""M20 多群組在發布、取消與重送交錯時的資料庫不變條件。"""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from b3d import m20_fleet as fleet


class FleetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.db = self.enterContext(closing(sqlite3.connect(self.root/"fleet.db")))
        self.db.executescript(fleet.SCHEMA)
        with self.db:
            self.db.executemany("INSERT INTO worlds(ordinal,target,gid) VALUES (?,?,?)",
                                [(0,"west",0), (1,"east",0), (2,"north",1)])
            self.db.executemany("INSERT INTO shards(gid) VALUES (?)", [(0,), (1,)])

    def submit(self, key="plan", targets=None, ticks=2):
        args = SimpleNamespace(key=key, target=targets, expected_release_id="0"*64,
                               ticks=ticks, max_groups=None)
        fleet.submit(self.db, args)

    def state(self):
        return tuple(list(self.db.execute(f"SELECT * FROM {name} ORDER BY rowid"))
                     for name in ("shards", "worlds", "items", "jobs"))

    def test_last_target_stale_rolls_back_entire_group(self):
        self.submit(targets=["west"])
        before = self.state()
        with self.assertRaises(fleet.Failure):
            fleet.publish(self.db, "plan", 0, b"uncommitted", {"west":2, "east":2})
        self.assertEqual(self.state(), before)

    def test_duplicate_subset_and_page_cursor(self):
        self.submit(targets=["west", "north", "west"])
        before = self.state()
        self.submit(targets=["north", "west"])
        self.assertEqual(self.state(), before)
        req = SimpleNamespace(action="inspect", key="plan", cursor=0, limit=1)
        first = fleet.summary(self.db, {}, req)
        self.assertEqual((first["items"][0]["target"], first["next_cursor"]), ("west", 2))
        req.cursor = first["next_cursor"]
        second = fleet.summary(self.db, {}, req)
        self.assertEqual((second["items"][0]["target"], second["next_cursor"]), ("north", None))

    def test_unknown_target_rolls_back_entire_submission(self):
        before = self.state()
        with self.assertRaises(fleet.Failure) as error:
            self.submit(targets=["east", "unknown"])
        self.assertEqual(error.exception.error["code"], "NOT_FOUND")
        self.assertEqual(self.state(), before)

    def test_late_publish_cannot_replace_new_job(self):
        self.submit("old", ["east"])
        with self.db:
            self.db.execute("UPDATE items SET status='cancelled' WHERE id='old'")
        self.submit("new", ["east"])
        fleet.publish(self.db, "new", 0, b"correct", {"east":2})
        before = self.state()
        fleet.publish(self.db, "old", 0, b"stale", {"east":4})
        self.assertEqual(self.state(), before)

    def test_corrupt_checkpoint_rejected_before_native_start(self):
        self.submit(targets=["north"])
        with self.db:
            self.db.execute("UPDATE shards SET checkpoint=?,checksum=? WHERE gid=1", (b"wrong", "0"*64))
        with patch.object(fleet, "advance") as advance:
            fleet.process(self.root, {}, "plan", 1, 2)
            advance.assert_not_called()
        status, error, tick = self.db.execute("SELECT status,error,tick FROM items").fetchone()
        self.assertEqual((status, json.loads(error)["code"], tick), ("failed", "REVISION_CONFLICT", 0))
