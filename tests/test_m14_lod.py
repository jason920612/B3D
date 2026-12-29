"""以獨立原生程序核對跨命令的群體分級及落點提交。"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import uuid


EXE = Path(os.environ.get("B3D_M14_EXE", ".runtime/game/build/b3d-game.exe")).resolve()


@unittest.skipUnless(EXE.exists(), "Build game with npc,physics and set B3D_M14_EXE")
class Lod(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.directory = folder.name

    def call(self, name, instance="west", **parameters):
        request = dict(protocol="1.0", request_id=uuid.uuid4().hex, operation="game." + name,
                       targets=[instance], parameters=parameters)
        proc = subprocess.run([str(EXE), "--root", self.directory],
                              input=json.dumps(request) + "\n", capture_output=True, text=True,
                              timeout=120)
        self.assertTrue(proc.stdout, proc.stderr)
        reply = json.loads(proc.stdout)
        self.assertTrue(reply["success"], reply)
        result = reply["result"]
        return result["items"][0] if "items" in result else result

    def read(self, tick, instance="west"):
        return self.call("npc.inspect", instance, entity_ids=["walker"], tick=tick,
                         channels=["level", "waiting", "position_m", "quest", "event_key"])["actors"][0]

    def test_blocked_reentry(self):
        player = {"position_m": [1, 0, 0]}
        for instance in ("east", "west"):
            member = dict(entity_id="walker", position_m=[0, 0, 0], destination_m=[100, 0, 0],
                          speed_mps=1, quest="deliver", event_key=instance, level="far")
            cfg = self.call("crowd.configure", instance, group_ids=["coast"], policy_digest="coast.v1",
                            tick=0, members=[member])
            self.assertEqual(cfg["member_count"], 1)
        self.call("npc.step", tick=61, lod_input=dict(sources=[]))
        self.assertAlmostEqual(self.read(61)["position_m"][0], 61 / 60)
        blocked = self.call("npc.step", tick=62, lod_input=dict(sources=[player], blocked_ids=["walker"]))
        self.assertEqual(blocked["lod"]["waiting"], ["walker"])
        self.assertEqual(self.read(62)["level"], "far")
        self.call("npc.step", tick=63, lod_input=dict(sources=[player]))
        actor = self.read(63)
        self.assertEqual(actor["level"], "near")
        self.assertEqual(actor["quest"], "deliver")
        self.assertEqual(actor["event_key"], "west")
        other = self.read(0, "east")
        self.assertEqual(other["level"], "far")
        self.assertEqual(other["event_key"], "east")
        self.assertEqual(other["position_m"], [0, 0, 0])

    def test_multistep_checkpoint(self):
        members = [dict(entity_id="walker", position_m=[125, 0, 0], destination_m=[0, 0, 0],
                        speed_mps=5, quest="deliver", event_key="mail", level="far")]
        for instance in ("batch", "split"):
            self.call("crowd.configure", instance, group_ids=["coast"], policy_digest="coast.v1",
                      tick=0, members=members)
        params = {"sources": [{"position_m": [0, 0, 0]}]}
        ticks = [5, 30, 61, 119, 120, 121, 165, 180, 181, 240, 260, 481, 540, 541, 600]
        a = self.call("npc.step", "batch", tick=ticks[-1], lod_input=params)
        for tick in ticks:
            b = self.call("npc.step", "split", tick=tick, lod_input=params)
        self.assertEqual(a["lod"], b["lod"])
        channels = ["level", "position_m", "updates", "due_tick", "advanced_tick",
                    "since_tick", "progress_m", "waiting", "reason", "quest", "event_key"]
        def inspect(instance):
            return self.call("npc.inspect", instance, entity_ids=["walker"], tick=ticks[-1],
                             channels=channels)["actors"][0]
        self.assertEqual(inspect("batch"), inspect("split"))
        self.assertEqual("mid", inspect("batch")["level"])


if __name__ == "__main__":
    unittest.main()
