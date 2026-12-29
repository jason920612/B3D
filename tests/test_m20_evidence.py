"""只在臨時目錄變動證據副本，永遠不改已存的發行組。"""
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from b3d import game, store
from b3d.m20 import digest
from b3d.m20_evidence import verify
from tests.test_cli import invoke

BEACON = Path(__file__).resolve().parents[1]/".runtime"/"m20"/"beacon"


def read(path):
    return json.loads(path.read_bytes())


def write(path, value):
    data = json.dumps(value).encode()
    path.write_bytes(data)
    return digest(data)


class EvidenceLocks(unittest.TestCase):
    def test_missing_manifest_and_unknown_file(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            index = dict(packages=[], external_distribution=False)
            index["release_id"] = digest(index)
            result = verify(root, index)
            self.assertFalse(result["complete"])
            self.assertEqual([i["machine"] for i in result["items"]], ["missing"]*8)
            pin = write(root/"checked.json", dict(release_id=index["release_id"], external_distribution=False,
                                                   evidence_sha256={"../private.json": "1"*64}, artifacts={}))
            result = verify(root, index, pin)
            self.assertEqual(result["issues"][0]["check"], "evidence_names")
            self.assertEqual(set(result["evidence_sha256"]), {"checked.json"})
            result = verify(root, index, "0"*64)
            self.assertFalse(result["pinned"])
            self.assertEqual(result["issues"][0]["check"], "sha256")


@unittest.skipUnless((BEACON/"checked.json").is_file(), "需先產生 beacon 跨平台證據。")
class BeaconEvidence(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.index = read(BEACON/"packages/index.json")
        self.checked = read(BEACON/"checked.json")
        result = verify(BEACON, self.index, digest((BEACON/"checked.json").read_bytes()))
        self.assertTrue(result["complete"], result)
        self.assertFalse(result["stable"] or result["clean_host_verified"])
        self.assertEqual([c["machine"] for c in result["items"]], ["local"]*8)
        for name in result["evidence_sha256"]:
            dest = self.folder/name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(BEACON/name, dest)

    def check(self, expected):
        result = verify(self.folder, self.index, digest((self.folder/"checked.json").read_bytes()))
        self.assertFalse(result["complete"] or result["stable"] or result["clean_host_verified"])
        failed = {(i["platform"], i["product"]):i["machine"] for i in result["items"] if i["machine"] != "local"}
        self.assertEqual(failed, expected, [i["issues"] for i in result["items"]])
        return result

    def test_missing_rebound_and_corrupt(self):
        key = "sdk-linux/report.json"
        report = read(self.folder/key)
        (self.folder/key).unlink()
        self.check({("linux-x64","sdk"): "missing"})
        report.update(clean_machine=True, sdk_sha256="a"*64)
        self.checked["evidence_sha256"][key] = write(self.folder/key, report)
        write(self.folder/"checked.json", self.checked)
        (self.folder/"packages/b3d-editor-windows-x64.zip").write_bytes(b"not a package")
        (self.folder/"host-server-win/binaries.txt").write_bytes(b"invalid")
        (self.folder/"lamp-linux/report.json").write_bytes(b"{}")
        result = self.check({("linux-x64","sdk"): "mismatch", ("windows-x64","server"): "mismatch",
                             ("windows-x64","editor"): "mismatch", ("linux-x64","editor"): "mismatch"})
        reasons = {e["check"] for c in result["items"] for e in c["issues"]}
        self.assertTrue({"sha256","size","sdk_identity"} <= reasons)

    def test_verify_cli_keeps_failed_matrix_and_blocks_preview(self):
        root = self.folder/"workspace"
        store.init(root, "實測")
        rid = self.index["release_id"]
        destination = game.data_root(root, "main")/"release"/rid
        shutil.copytree(self.folder/"packages", destination)
        pin = digest((self.folder/"checked.json").read_bytes())

        def run(op, *args):
            return invoke("game", "release", op, "coast", "--workspace", str(root),
                          "--release-id", rid, *args)

        def success(op, *args):
            code, reply = run(op, *args)
            self.assertEqual(code, 0, reply.get("error", {}).get("message"))
            return reply["result"]

        invalid = run("verify", "--evidence-manifest-sha256", pin)[1]
        self.assertEqual(invalid["error"]["code"], "INVALID_ARGUMENT")
        legacy = success("verify")["report"]
        self.assertNotIn("evidence", legacy)
        self.assertEqual({c["machine"] for c in legacy["items"]}, {"unverified"})
        args = ("--evidence-dir", str(self.folder), "--evidence-manifest-sha256", pin)
        ok = success("verify", *args)["report"]
        self.assertTrue(ok["evidence"]["complete"] and ok["evidence"]["pinned"] and ok["preview"])
        self.assertFalse(ok["stable"])
        (self.folder/"sdk-linux/report.json").unlink()
        code, reply = run("verify", *args)
        self.assertNotEqual(code, 0)
        self.assertEqual(reply["error"]["code"], "EXECUTION_FAILED")
        report = reply["error"]["details"]["report"]
        self.assertFalse(report["preview"] or report["stable"] or report["evidence"]["complete"])
        self.assertEqual(len(report["items"]), 8)
        self.assertEqual([(c["product"],c["platform"],c["machine"]) for c in report["failures"]],
                         [("sdk","linux-x64","missing")])
        status = success("inspect")
        self.assertEqual(status["reports"], [legacy, ok, report])
        self.assertEqual(status["channels"], [])
        failed = run("promote", "--channel", "preview", "--expected-generation", "0",
                     "--expected-release-id", "null")[1]
        self.assertEqual(failed["error"]["code"], "EXECUTION_FAILED")
        self.assertEqual(success("inspect")["channels"], [])
