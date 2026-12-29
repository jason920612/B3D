"""用獨立暫存清單核對兩代證據格式，不啟動產品或替實機授信。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b3d import m20, m20_evidence as evidence
from scripts import m20_independent as field


class StreamEvidence(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.network = dict(network_version="1.0", schema_digest="d"*64, action_digest="f"*64,
                            simulation_digest="b"*64, physics_profile="island.si.v1", tick_rate=60)
        self.index = dict(packages=[], compatibility=dict(network=self.network), external_distribution=False)
        self.index["release_id"] = m20.digest(self.index)
        self.files = {key:{} for key in evidence._reports(True)}
        self.files["packages/index.json"] = self.index
        self.items = {}
        for platform, exe, key in (("windows-x64", ".exe", "a"), ("linux-x64", "", "b")):
            server = "b3d-server" + exe
            for product in ("server", "editor"):
                self.items[product, platform] = dict(product=product, platform=platform, issues=[],
                                                     artifact_id=key*64, bindings={})
            self.items["server", platform]["bindings"][server] = key*64
            self.items["editor", platform]["bindings"] = {
                ".runtime/game/build/b3d-game.exe": "c"*64, ".runtime/game/build/"+server: key*64}
            self.files[self.name(platform)] = dict(
                host_sha256="c"*64, server_sha256=key*64, handshake=dict(self.network), shutdown=True,
                subscriptions={role:dict(ticks=[1, 2, 3], applied_tick=3, view_tick=3, applied_digest=d*64,
                                         visible_digest=d*64, server_digest=d*64)
                               for role, d in (("player", "d"), ("spectator", "e"))})

    @staticmethod
    def name(platform="linux-x64"):
        return "evidence/editor-stream-" + platform.split("-")[0] + ".json"

    def verify(self, damaged=None):
        pins = {}
        for path, obj in self.files.items():
            target = self.root/path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(m20.encode(obj))
            pins[path] = m20.digest(obj)
        summary = dict(release_id=self.index["release_id"], external_distribution=False, artifacts={},
                       evidence_sha256=pins)
        (self.root/"checked.json").write_bytes(m20.encode(summary))
        if damaged:
            (self.root/damaged).write_bytes(b"{}")
        bundle = evidence.Bundle(self.root, self.index)
        bundle.load(m20.digest(summary))
        result = dict(items=list(self.items.values()), issues=[])
        bundle.check_streams(result)
        return result

    def test_both_streams_required_only_with_embedded_authority(self):
        self.assertEqual(len(self.files), 40)
        checked = self.verify()
        self.assertTrue(checked["editor_streams_required"])
        for platform in ("windows-x64", "linux-x64"):
            editor = self.items["editor", platform]
            self.assertFalse(editor["issues"])
            self.assertEqual(editor["editor_stream"]["scope"], "local_editor_loopback")
            editor["bindings"].clear()
            del self.files[self.name(platform)]
        self.assertEqual(len(self.files), 38)
        self.assertNotIn("editor_streams_required", self.verify())

    def test_cannot_suppress_both_reports(self):
        del self.files[self.name()], self.files[self.name("windows-x64")]
        self.verify()
        for platform in ("windows-x64", "linux-x64"):
            self.assertEqual(self.items["editor", platform]["issues"][0]["code"], "missing")

    def test_missing_base_report_in_stream_release(self):
        del self.files["channels.json"]
        self.assertEqual(self.verify()["issues"][0]["file"], "channels.json")

    def test_digest_mismatch_is_local_to_editor(self):
        self.verify(self.name())
        self.assertEqual(self.items["editor", "linux-x64"]["issues"][0]["check"], "sha256")
        self.assertFalse(self.items["editor", "windows-x64"]["issues"])

    def test_wrong_dedicated_server(self):
        self.items["server", "linux-x64"]["bindings"]["b3d-server"] = "a"*64
        self.verify()
        self.assertEqual(self.items["editor", "linux-x64"]["issues"][0]["check"], "editor_server_binding")

    def test_unexpected_platform_sidecar(self):
        self.items["editor", "linux-x64"]["bindings"][".runtime/game/build/b3d-server.exe"] = "a"*64
        self.verify()
        self.assertEqual(self.items["editor", "linux-x64"]["issues"][0]["check"], "editor_server_binding")

    def test_invalid_handshake_and_replica(self):
        stream = self.files[self.name()]
        stream["handshake"]["simulation_digest"] = "5"*64
        self.files[self.name("windows-x64")]["subscriptions"]["player"]["visible_digest"] = "0"*64
        self.verify()
        self.assertEqual(self.items["editor", "linux-x64"]["issues"][0]["check"], "editor_authority")
        self.assertEqual(self.items["editor", "windows-x64"]["issues"][0]["check"], "editor_replica")

    def test_wrong_role_or_missing_tick(self):
        self.files[self.name()]["subscriptions"].pop("spectator")
        self.files[self.name("windows-x64")]["subscriptions"]["spectator"]["ticks"] = [1, 3]
        self.verify()
        self.assertEqual(self.items["editor", "linux-x64"]["issues"][0]["check"], "editor_roles")
        self.assertEqual(self.items["editor", "windows-x64"]["issues"][0]["check"], "editor_ticks")

    def test_field_editor_checks_original_server_without_claiming_stream(self):
        server = dict(network=self.network, files=[dict(path="b3d-server", sha256="a"*64)])
        index = dict(self.index, packages=[dict(platform="linux-x64", product="server",
                                              filename="b3d-server-linux-x64.tar.gz")])
        editor = dict(network=None, files=[dict(path=".runtime/game/build/b3d-server", sha256="a"*64)])
        with patch.object(field.m20.archive, "verify", return_value=server):
            field.verify_editor_sidecar(editor, "linux-x64", index, self.root/"index.json")
            server["files"][0]["sha256"] = "b"*64
            with self.assertRaisesRegex(ValueError, "field_editor_server"):
                field.verify_editor_sidecar(editor, "linux-x64", index, self.root/"index.json")


if __name__ == "__main__":
    unittest.main()
