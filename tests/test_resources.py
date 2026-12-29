"""驗證工作空間預算、動態壓力與未釋放租約。"""
from contextlib import closing
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from b3d import B3DError, resources, store


MB = 1024 * 1024


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        store.init(self.root, "budget")
        self.sample = self.enterContext(patch.object(resources, "_sample"))
        self.sample.return_value = (8, 8192*MB, 4096*MB, 16384*MB, 4096*MB)

    def query(self, op="inspect", **params):
        return resources.dispatch(self.root, {"operation": "resource." + op, "parameters": params})

    def test_persistent_partial_configuration(self):
        self.assertEqual(self.query("list")["items"][0]["slots"], 2)
        self.assertEqual(self.query("configure", slots=6, cpu_threads=3)["slots"], 3)
        self.assertEqual(self.query("configure", ram_mb=1024)["slots"], 2)
        self.assertEqual(self.query()["policy"], {"slots": 6, "ram_mb": 1024, "cpu_threads": 3})
        self.assertEqual(self.query("configure", slots=1)["worker_threads"], 3)

    def test_low_memory_and_disk_recovery(self):
        self.sample.return_value = (8, 8192*MB, 900*MB, 16384*MB, 4096*MB)
        exhausted = self.query()
        self.assertEqual(exhausted["reason"], "ram_available")
        self.assertEqual(exhausted["slots"], 0)
        self.assertFalse(exhausted["impossible"])
        self.sample.return_value = (8, 8192*MB, 4096*MB, 16384*MB, 300*MB)
        self.assertEqual(self.query()["reason"], "disk_available")
        self.sample.return_value = (8, 8192*MB, 4096*MB, 16384*MB, 4096*MB)
        self.assertEqual(self.query()["available_slots"], 2)
        self.assertTrue(self.query("configure", ram_mb=511)["impossible"])

    def test_lease_accounting(self):
        with closing(store.connect(self.root)) as db:
            db.execute("CREATE TABLE tasks(status TEXT,lease REAL)")
            db.executemany("INSERT INTO tasks VALUES(?,?)", [
                ("running", time.time()+600), ("cancelled", time.time()+600),
                ("running", 0), ("queued", None)])
        result = self.query()
        self.assertEqual(result["active"], 2)
        self.assertEqual(result["queued"], 1)
        self.assertEqual(result["available_slots"], 0)
        self.assertEqual(result["reason"], "slots")
        self.assertEqual(self.query("configure", slots=4)["available_slots"], 2)

    def test_invalid_configuration_does_not_mutate(self):
        for value in (False, -1, 0, 3.5, "3", 2**63):
            with self.assertRaises(B3DError):
                self.query("configure", slots=6, ram_mb=value)
        self.assertEqual(self.query()["slots"], 2)
        with self.assertRaises(B3DError):
            resources.dispatch(self.root, {"operation": "resource.inspect", "targets": ["other"]})
