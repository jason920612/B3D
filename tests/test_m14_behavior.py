"""用固定原生執行檔重現 M14-A01 和 A05。"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


EXE = Path(os.environ.get("B3D_M14_EXE", ".runtime/m14/check/b3d-game.exe")).resolve()


@unittest.skipUnless(EXE.is_file(), "B3D_M14_EXE 未建置")
class Behavior(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root = temp.name
        self.calls = []

    def tearDown(self):
        if directory := os.environ.get("B3D_M14_REPORT"):
            path = Path(directory)
            path.mkdir(exist_ok=True, parents=True)
            (path / (self._testMethodName + ".json")).write_text(json.dumps({
                "engine_sha256": hashlib.sha256(EXE.read_bytes()).hexdigest(),
                "requests": self.calls,
            }, ensure_ascii=False), encoding="utf-8")

    def run_game(self, instance, params, op="npc.step", error=None):
        request = {"protocol": "1.0", "request_id": "npc-" + str(len(self.calls)),
                   "operation": "game." + op, "parameters": params, "targets": [instance]}
        proc = subprocess.run([str(EXE), "--root", self.root], input=json.dumps(request)+"\n",
                              text=True, encoding="utf-8", capture_output=True, timeout=60)
        self.assertTrue(proc.stdout, proc.stderr)
        response = json.loads(proc.stdout)
        self.calls.append({"input": request, "output": response})
        if error:
            self.assertEqual(error, response["error"]["code"])
            return
        self.assertTrue(response.get("success"), response)
        return response["result"]["items"][0]

    def test_a01(self):
        def player(x):
            return [{"entity_id": "hero", "position_m": [x, 0, 0]}]
        one = self.run_game("city", {"tick": 1, "profile": {"period": 1, "memory_ticks": 3},
            "agents": [{"entity_id": "guard"}], "targets": player(4)})["actors"]["guard"]
        self.assertEqual("visible", one["sample"]["status"])
        self.assertGreater(one["control"]["applied_delta"][0], 0)
        door = {"entity_id": "door", "position_m": [.7, 0, 1.5], "shape": {"half_m": [.1, 1, 1.5]}}
        two = self.run_game("city", {"tick": 2, "targets": player(1.2), "bodies": [door]})
        self.assertEqual([], two["events"])
        actor = two["actors"]["guard"]
        self.assertEqual("door", actor["sample"]["blocker"])
        self.assertEqual([4, 0, 0], actor["goal"])
        self.assertNotIn("position_m", actor["sample"])
        missing = {"partition_id": "bridge", "loaded": False, "min_m": [.5, -1, 0], "max_m": [1, 1, 2]}
        for tick in [3, 4]:
            res = self.run_game("city", {"tick": tick, "bodies": [], "partitions": [missing]})
            self.assertEqual([], res["events"])
            actor = res["actors"]["guard"]
            self.assertEqual("unknown", actor["sample"]["status"])
            self.assertEqual(tick == 3, "goal" in actor)
        self.assertEqual("idle", actor["feedback"]["action"])
        clear = self.run_game("city", {"tick": 5, "partitions": []})
        self.assertEqual("npc.attack", clear["events"][0]["type"])
        self.assertEqual([], self.run_game("city", {"tick": 6})["events"])
        self.assertEqual("cooldown", self.run_game("city", {"tick": 6, "entity_ids": ["guard"],
            "channels": ["feedback"]}, "npc.inspect")["actors"][0]["feedback"]["status"])
        self.run_game("city", {"tick": 6, "entity_ids": ["guard"], "action": "pause"}, "npc.control")
        self.assertEqual("inactive", self.run_game("city", {"tick": 7})["actors"]["guard"]["feedback"]["status"])

    def test_a05(self):
        def run(name, workers):
            inputs = {"tick": 1, "seed": 781, "workers": workers,
                      "agents": [{"entity_id": str(i), "position_m": [0, i*2, 0]} for i in range(6)],
                      "targets": [{"entity_id": "hero", "position_m": [5, 3, 0]}]}
            results = []
            for tick in range(1, 11):
                r = self.run_game(name, inputs if tick == 1 else {"tick": tick})
                results.append((r["actors"], r["events"]))
            return results
        for tick, (a, b) in enumerate(zip(run("a", 1), run("b", 4)), 1):
            self.assertEqual(a, b, f"first divergence at {tick}")
        self.run_game("a", {"tick": 11, "steer_module": "missing"}, error="CAPABILITY_UNAVAILABLE")
        self.assertEqual(self.run_game("a", {"tick": 11})["actors"],
                         self.run_game("b", {"tick": 11})["actors"])
        self.assertEqual(6, len(self.run_game("a", {"tick": 12, "steer_module": "cautious.v1"})["actors"]))

    @unittest.skipUnless(os.environ.get("B3D_M14_PLAY") == "1", "需要 M10 整合建置")
    def test_play_restore(self):
        start = self.run_game("island", {"npc": {"agents": [
            {"entity_id": "watch", "position_m": [-12, 32, 0]}]}}, "play.start")
        instance = start["instance_id"]
        self.run_game(instance, {"ticks": 3}, "play.step")
        saved = self.run_game(instance, {}, "play.save")
        other = self.run_game(saved["snapshot_id"], {}, "play.restore")["instance_id"]
        def next_frame(key):
            self.run_game(key, {"ticks": 3}, "play.step")
            return self.run_game(key, {"tick": 6, "entity_ids": ["watch"],
                "channels": ["position_m", "sample", "control", "random_stream", "feedback"]},
                "npc.inspect")["actors"][0]
        frame = next_frame(instance)
        self.assertEqual(frame, next_frame(other))
        self.assertIn("applied_delta", frame["control"])
        self.assertIn("tick", frame["sample"])
        self.run_game(other, {"tick": 7}, error="INVALID_ARGUMENT")

    def test_compile(self):
        for nodes in [
            [{"kind": "selector", "id": "a", "children": ["a"]}],
            [{"kind": "condition", "id": "a", "field": "none", "equals": True}],
            [{"kind": "action", "id": k, "action": "set", "set": {"self.v": True}} for k in ("a", "b")],
        ]:
            self.run_game("plan", {"graph": {"nodes": nodes, "root": "a"},
                "blackboard": {"self.v": "bool"}}, "npc.compile", error="INVALID_ARGUMENT")
        compiled = self.run_game("plan", {"profile": {"period": 1, "node_budget": 1},
            "graph": {"nodes": [{"kind": "sequence", "id": "root", "children": ["set", "wait"]},
                                {"kind": "action", "id": "set", "action": "set", "set": {"group.alert": True}},
                                {"kind": "wait", "id": "wait", "ticks": 1},
                                {"kind": "action", "id": "unused", "action": "idle"}], "root": "root"},
            "blackboard": {"group.alert": "bool"}}, "npc.compile")
        self.assertEqual(["unused"], compiled["unreachable"])
        at2 = self.run_game("city", {"tick": 2, "source_id": "plan", "agents": [{"entity_id": "a"}]})
        self.assertNotIn("group.alert", at2["actors"]["a"]["blackboard"])
        at3 = self.run_game("city", {"tick": 3})
        self.assertTrue(at3["actors"]["a"]["blackboard"]["group.alert"])


if __name__ == "__main__":
    unittest.main()
