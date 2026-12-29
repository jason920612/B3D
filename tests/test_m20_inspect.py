"""M20 唯讀發行查詢。所有寫入僅在新建工作空間。"""
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from b3d import B3DError, game, m20, store
from scripts.m20_candidate import call
from tests.test_cli import invoke


class InspectTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)/"發行檢查"
        store.init(self.root, "查驗")
        self.path = game.data_root(self.root, "main")/"release"
        self.path.mkdir(parents=True)
        self.rid = self.fixture("coast")

    def fixture(self, target):
        index = dict(targets=[target], packages=[], plan_id="a"*64, compatibility={"save": None})
        rid = m20.digest(index)
        folder = self.path/rid
        folder.mkdir()
        (folder/"index.json").write_bytes(m20.encode(dict(index, release_id=rid)))
        return rid

    def inspect(self, **params):
        return call(self.root, "inspect", dict(release_id=self.rid, **params))

    def error(self, expected, **params):
        with self.assertRaises(B3DError) as exc:
            self.inspect(**params)
        self.assertEqual(exc.exception.code, expected)

    def test_default_and_validation(self):
        self.assertEqual(set(self.inspect()), {"index", "reports", "channels"})
        self.assertEqual(self.inspect(section="reports")["items"], [])
        self.assertEqual(self.inspect(section="packages")["total"], 0)
        self.assertEqual(self.inspect(section="compatibility")["items"], [{"field": "save", "value": None}])
        self.error("INVALID_ARGUMENT", section="diff")
        self.error("INVALID_ARGUMENT", compare_release_id=self.fixture("other"))
        self.error("INVALID_ARGUMENT", compare_release_id="../index.json")
        self.error("INVALID_ARGUMENT", section="reports", compare_release_id=self.rid)
        self.error("INVALID_ARGUMENT", cursor="bad", section="channels")
        self.error("INVALID_ARGUMENT", section="sources", limit=201)
        self.error("INVALID_ARGUMENT", limit=1)
        self.assertFalse((self.path/"history.db").exists())

    def test_candidate_files_history_and_paging(self):
        binaries = m20.PROJECT/".runtime"/"game"/"build"
        required = ["b3d-install.exe", "b3d-server.exe"]
        if any(not (binaries/name).is_file() for name in required):
            self.skipTest("需要 Windows x64 的本地 b3d-install 與 b3d-server 建置。")
        staging = self.root/"input"
        staging.mkdir()
        for name in required:
            shutil.copyfile(binaries/name, staging/name)

        def build(notes):
            plan = call(self.root, "plan", dict(products=["server"], platforms=["windows-x64"],
                        build_dirs={"windows-x64": "input"}, notes=notes))
            return call(self.root, "build", {"plan_id": plan["plan_id"]})["release_id"]

        before = build("first")
        handshake = dict(network_version=1, schema_digest="a"*64, action_digest="b"*64,
                         simulation_digest="c"*64, physics_profile="fixed", tick_rate=60)
        (staging/"handshake.json").write_text(json.dumps(handshake))
        self.rid = build("second")
        default = self.inspect()
        self.assertEqual(default["reports"], [])
        self.assertFalse((self.path/"history.db").exists())
        self.assertEqual(self.inspect(section="packages")["items"], default["index"]["packages"])
        first = self.inspect(section="sources", limit=2)
        code, reply = invoke("game", "release", "inspect", "coast", "--workspace", str(self.root),
                             "--release-id", self.rid, "--section", "sources", "--cursor", first["next_cursor"])
        self.assertEqual(code, 0, reply)
        sources = first["items"] + reply["result"]["items"]
        self.assertEqual(first["total"], len(sources))
        self.assertEqual(sources[0]["plan_id"], default["index"]["plan_id"])
        self.assertEqual(next(row["artifact_id"] for row in sources if row["kind"] == "package"),
                         default["index"]["packages"][0]["artifact_id"])
        self.assertIn("handshake.json", [i.get("path") for i in sources])
        self.assertFalse(any("build_dirs" in row for row in sources))
        self.error("PLAN_EXPIRED", section="packages", cursor=first["next_cursor"])
        diff = self.inspect(compare_release_id=before)
        page = self.inspect(compare_release_id=before, limit=1)
        rest = self.inspect(compare_release_id=before, cursor=page["next_cursor"])
        self.assertEqual(page["items"] + rest["items"], diff["items"])
        self.error("PLAN_EXPIRED", compare_release_id=self.rid, cursor=page["next_cursor"])
        self.assertEqual(self.inspect(compare_release_id=self.rid)["total"], 0)
        self.assertTrue(any(i.get("field") == "compatibility" for i in diff["items"]))
        self.assertTrue(any(i.get("path") == "handshake.json" and i["change"] == "added" for i in diff["items"]))
        self.assertTrue(any(i.get("path") == "notices/provenance.json" for i in diff["items"]))
        for n, rid in enumerate([before, self.rid]):
            call(self.root, "verify", {"release_id": rid})
            call(self.root, "promote", dict(channel="preview", expected_generation=n, release_id=rid,
                                         expected_release_id=None if not n else before))
        call(self.root, "verify", {"release_id": self.rid})
        legacy = self.inspect()
        for section in ("reports", "channels"):
            a = self.inspect(section=section, limit=1)
            b = self.inspect(section=section, cursor=a["next_cursor"], limit=1)
            self.assertEqual(a["items"] + b["items"], legacy[section])
            self.assertIsNone(b["next_cursor"])
        cursor = self.inspect(section="reports", limit=1)["next_cursor"]
        call(self.root, "verify", {"release_id": self.rid})
        self.error("PLAN_EXPIRED", section="reports", cursor=cursor)
        (self.path/before/default["index"]["packages"][0]["filename"]).write_bytes(b"damaged")
        self.error("EXECUTION_FAILED", compare_release_id=before)
        plan = self.path/(default["index"]["plan_id"]+".json")
        plan.write_bytes(b"{}")
        self.error("EXECUTION_FAILED", section="sources")
        self.assertEqual(len(self.inspect()["reports"]), 3)
        self.assertEqual(self.inspect()["channels"], legacy["channels"])
