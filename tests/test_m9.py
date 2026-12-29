"""M9 原生協議測試，另開暫存根，不接觸原場景。"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
EXE = Path(os.environ.get("B3D_M9_EXE", ROOT / ".runtime/m9/check/b3d-game.exe"))
if not EXE.exists() and "B3D_M9_EXE" not in os.environ:
    EXE = ROOT / ".runtime/game/build/b3d-game.exe"


class Physics:
    def __init__(self):
        if not EXE.exists():
            raise unittest.SkipTest("Build the physics module or set B3D_M9_EXE")
        self.temp = tempfile.TemporaryDirectory()
        self.target = "island"

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.temp.cleanup()

    def call(self, verb, targets=None, request_id=None, **params):
        req = {"protocol": "1.0", "request_id": request_id or uuid4().hex,
               "operation": "game.physics." + verb, "targets": targets or [self.target],
               "parameters": params}
        proc = subprocess.run([EXE, "--root", self.temp.name], input=json.dumps(req) + "\n",
                              text=True, capture_output=True, encoding="utf-8", timeout=180)
        if not proc.stdout:
            raise RuntimeError(f"Native host {proc.returncode}: {proc.stderr}")
        result = json.loads(proc.stdout)
        if os.environ.get("M9_EVIDENCE_DIR"):
            out = Path(os.environ["M9_EVIDENCE_DIR"])
            out.mkdir(parents=True, exist_ok=True)
            with (out / "native.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps({"request": req, "reply": result}, separators=(",", ":")) + "\n")
        if not result["success"]:
            raise RuntimeError(json.dumps(result["error"]))
        items = result["result"]["items"]
        return items[0] if len(items) == 1 else items

    def configure(self, **p):
        if "restore_from" not in p:
            p.setdefault("backend", os.environ.get("M9_BACKEND", "sweep"))
        return self.call("configure", **p)

    def step(self, ticks=1, intents=None, **p):
        return self.call("intent", ticks=ticks, intents=intents or [], **p)

    def inspect(self, **p):
        return self.call("inspect", **p)

    def query(self, **p):
        return self.call("query", **p)


class PhysicsReplay(unittest.TestCase):
    def test_snapshot_replay_and_cancel(self):
        bodies = [{"entity_id": "stone", "mode": "dynamic", "shape": {"kind": "sphere"},
                   "position_m": [0, 0, 1]}, {"entity_id": "floor", "position_m": [0, 0, -.5]}]
        with Physics() as sim:
            sim.configure(bodies=bodies, targets=["island", "other"])
            sim.step(ticks=12)
            self.assertEqual(sim.inspect(targets=["other"])["tick"], 0)
            sim.configure(restore_from="island", tick=12, targets=["restored"])
            a, b = sim.step(ticks=60, targets=["island", "restored"], trace=True)
            self.assertEqual(a["trace"], b["trace"])
            self.assertEqual(a["trace"][12], sim.inspect(tick=25)["digest"])
            rid = "game_" + uuid4().hex
            (Path(sim.temp.name) / (rid + ".cancel")).touch()
            with self.assertRaisesRegex(RuntimeError, "CANCELLED"):
                sim.step(request_id=rid)
            self.assertEqual(sim.inspect()["tick"], 72)
            self.assertEqual(sim.step(targets=["restored"])["tick"], 73)

    def test_intent_dedup(self):
        with Physics() as sim:
            sim.configure(bodies=[{"entity_id": "stone", "mode": "dynamic"}], gravity_mps2=[0]*3)
            impulse = dict(entity_id="stone", kind="impulse", impulse_ns=[2, 0, 0],
                           point_m=[0]*3, source="a", sequence=19, tick=2)
            for _ in range(2):
                self.assertEqual(sim.step(ticks=0, intents=[impulse])["accepted"], 1)
            self.assertEqual(sim.step(ticks=2)["bodies"][0]["velocity_mps"], [2, 0, 0])
            with self.assertRaisesRegex(RuntimeError, "IDEMPOTENCY_CONFLICT"):
                sim.step(intents=[dict(impulse, impulse_ns=[-2, 0, 0])])
            with self.assertRaisesRegex(RuntimeError, "NOT_FOUND"):
                sim.inspect(tick=3)

    def test_invalid_colliders(self):
        with Physics() as sim:
            for extra in [dict(mass_kg=0), dict(inertia_kg_m2=[1, 1, 3]),
                          dict(shape=dict(kind="sphere", radius_m=-1)),
                          dict(shape=dict(kind="static_mesh", triangles=[]))]:
                with self.assertRaisesRegex(RuntimeError, "INVALID_ARGUMENT"):
                    sim.configure(bodies=[dict(entity_id="a", mode="dynamic", **extra)])
