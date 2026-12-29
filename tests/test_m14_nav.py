"""M14-A02. Native host, isolated persistent storage, no fixture mutation."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import uuid


EXE = Path(os.environ.get("B3D_M14_EXE", ".runtime/m14/check/b3d-game.exe")).resolve()


def floor(key, x0, y0, x1, y1, z=0, z1=None, **kw):
    return dict(id=key, min_m=[x0, y0, z], max_m=[x1, y1, z if z1 is None else z1], **kw)


def endpoint(x, y, z=0, cell="0,0"):
    return dict(cell_id=cell, position_m=[x, y, z])


def coast():
    # The west bank connects to the east via a short bridge and a long coast path.
    return [
        dict(cell_id="0,0", cell_revision=1, collision_digest="bank",
             surfaces=[floor("west", 0, 0, 1, 4), floor("bridge", 1, 0, 3, 1),
                       floor("coast", 1, 3, 3, 4)]),
        dict(cell_id="1,0", cell_revision=1, collision_digest="east",
             surfaces=[floor("east", 3, 0, 4, 4)])
    ]


@unittest.skipUnless(EXE.is_file(), "Build npc module and set B3D_M14_EXE")
class Nav(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.source = "island.relight"
        self.calls = []

    def tearDown(self):
        if directory := os.environ.get("B3D_M14_REPORT"):
            path = Path(directory)
            path.mkdir(exist_ok=True, parents=True)
            report = {"engine_sha256": hashlib.sha256(EXE.read_bytes()).hexdigest(),
                      "requests": self.calls}
            (path / ("nav_" + self._testMethodName + ".json")).write_text(
                json.dumps(report, ensure_ascii=False), encoding="utf-8")

    def invoke(self, op, target, parameters, *, fail=False):
        q = dict(protocol="1.0", request_id=uuid.uuid4().hex, operation="game." + op,
                 targets=[target], parameters=parameters)
        run = subprocess.run([str(EXE), "--root", self.root], capture_output=True,
                             input=json.dumps(q) + "\n", text=True, timeout=90)
        self.assertTrue(run.stdout, run.stderr)
        out = json.loads(run.stdout)
        self.calls.append({"input": q, "output": out})
        if fail:
            self.assertFalse(out["success"], out)
            return out["error"]["code"]
        self.assertTrue(out["success"], out)
        result = out["result"]
        item = dict(result["items"][0] if "items" in result else result)
        if "target" in item:
            self.assertEqual(item.pop("target"), target)
        return item

    def build(self, cells, *, world_revision="", fail=False, **settings):
        p = dict(cell_ids=[c["cell_id"] for c in cells], profile_ref="guard",
                 build_settings=dict(cells=cells, **settings), world_revision=world_revision)
        r = self.invoke("nav.build", self.source, p, fail=fail)
        if not fail:
            self.digest = r["profile_digest"]
        return r

    def path(self, instance="alpha", fail=False, **kw):
        q = dict(start=endpoint(.5, .5), goal=endpoint(3.5, .5, cell="1,0"),
                 source_id=self.source, tick=1, profile_digest=self.digest)
        return self.invoke("nav.path", instance, q | kw, fail=fail)

    def test_bridge(self):
        compiled = self.build(coast())
        before = self.path()
        self.assertEqual("complete", before["status"])
        self.assertEqual(before, self.path("beta"))
        self.assertIn("bridge", [s["surface_id"] for s in before["corridor"]])
        closed = dict(blocked_ids=["bridge"], block_revision=1, previous_ticket=before["ticket"])
        waiting = self.path(ready_cells=["0,0"], **closed)
        self.assertEqual("partial", waiting["status"])
        self.assertEqual(["1,0"], waiting["missing_cells"])
        self.assertEqual({"0,0"}, {s["cell_id"] for s in waiting["corridor"]})
        self.assertIn("block_revision", waiting["rejected_previous"])
        detour = self.path(**closed)
        self.assertEqual("complete", detour["status"])
        self.assertGreater(detour["cost"], before["cost"])
        self.assertIn("coast", [s["surface_id"] for s in detour["corridor"]])
        self.assertNotIn("bridge", [s["surface_id"] for s in detour["corridor"]])
        self.assertEqual(before, self.path("beta"))
        self.assertEqual("unreachable", self.path(blocked_ids=["coast", "bridge"])["status"])
        self.assertEqual("pending", self.path(expansion_budget=1)["status"])
        self.assertEqual("INVALID_ARGUMENT", self.path(start=endpoint(50, 20), fail=True))
        self.assertEqual("INVALID_ARGUMENT", self.build(coast(), links=[{}], fail=True))
        broken = coast()
        broken[0]["portals"] = [dict(to="1,0", boundary_digest="crossing")]
        self.assertEqual("INVALID_ARGUMENT", self.build(broken, fail=True))
        self.assertEqual(before, self.path())
        changed = coast()
        changed[1]["cell_revision"] += 1
        rebuilt = self.build(changed)
        self.assertEqual(["0,0", "1,0"], rebuilt["rebuilt_cells"])
        self.assertNotEqual(compiled["manifest_digest"], rebuilt["manifest_digest"])
        new = self.path(previous_ticket=before["ticket"])
        self.assertIn("manifest_digest", new["rejected_previous"])
        self.assertEqual([], self.build(changed)["rebuilt_cells"])

    def test_layers_and_link(self):
        cells = coast()[:1]
        cells[0]["surfaces"] = [
            floor("low", 0, 0, 4, 1), floor("high", 0, 0, 4, 1, 3),
            floor("cliff", 0, 2, 1, 3, 0, 2),
            floor("under", 0, 4, 2, 5), floor("ceiling", 0, 4, 2, 5, 1.5)]
        bottom, top = endpoint(.5, .5), endpoint(.5, .5, 3)
        ladder = {"id": "up", "kind": "ladder", "from": bottom, "to": top, "failure": bottom,
                  "condition": "key", "bidirectional": False, "capacity": 1}
        result = self.build(cells, links=[ladder])
        self.assertEqual({"cliff": 1, "under": 2}, result["unwalkable"])
        self.assertEqual("unreachable", self.path(goal=top)["status"])
        self.assertEqual("unreachable", self.path(start=top, goal=bottom, conditions=["key"])["status"])
        self.assertEqual(ladder, self.path(goal=top, conditions=["key"])["corridor"][-1]["link"])

    @unittest.skipUnless(os.environ.get("B3D_M14_WORLD"), "Requires world + npc")
    def test_stream(self):
        plan = self.invoke("world.plan", self.source, dict(cells=["0,0", "1,0"]))
        rev = self.invoke("world.build", self.source, dict(plan_id=plan["plan_id"]))["revision"]
        # Align the authored bank seam with M12's 256 m cell boundary.
        cells = coast()
        for cell in cells:
            for surface in cell["surfaces"]:
                for field in ("min_m", "max_m"):
                    x, y, z = surface[field]
                    surface[field] = [253+x, 32+y, 10+z]
        self.build(cells, world_revision=rev)
        def create():
            p = dict(fixture="counter", seed=17, step=dict(numerator=1, denominator=60))
            return self.invoke("runtime.create", self.source, p)["instance_id"]
        a, b = create(), create()
        world = dict(world_id=self.source, world_revision=rev, start=endpoint(253.5, 32.5, 10),
                     goal=endpoint(256.5, 32.5, 10, cell="1,0"))
        before = self.path(b, **world)
        self.assertEqual("complete", before["status"])
        self.assertTrue(before["stream"]["committed"])
        initial = self.path(a, **(world | dict(goal=endpoint(255.5, 35.5, 10))))
        self.assertEqual(["0,0"], initial["stream"]["ready_cells"])
        self.assertEqual([], initial["missing_cells"])
        body = dict(entity_id="guard", position=initial["corridor"][-1]["position_m"],
                    velocity_mps=[0, 0, 0], mode="dynamic",
                    shape=dict(kind="sphere", radius_m=.25))
        staged = self.invoke("world.stream", a, dict(tick=2, sources=[], bodies=[body]))
        self.assertEqual("0,0", staged["bodies"][0]["owner_cell"])
        closed = dict(blocked_ids=["bridge"], block_revision=1, previous_ticket=before["ticket"])
        delayed = self.path(a, tick=3, stream_budget=dict(concurrent=0), **closed, **world)
        self.assertFalse(delayed["stream"]["committed"])
        self.assertEqual("partial", delayed["status"])
        self.assertIn("block_revision", delayed["rejected_previous"])
        self.assertIn("1,0", delayed["missing_cells"])
        self.assertTrue(all(s["cell_id"] == "0,0" for s in delayed["corridor"]))
        held = self.invoke("world.inspect", a, dict(residency=True))
        self.assertEqual(2, held["tick"])
        self.assertEqual(staged["bodies"], held["bodies"])
        retried = self.path(a, tick=4, stream_tick=3, **closed, **world)
        self.assertEqual("complete", retried["status"])
        self.assertIn("coast", [s["surface_id"] for s in retried["corridor"]])
        dest = next(s["position_m"] for s in retried["corridor"] if s["cell_id"] == "1,0")
        self.assertEqual(delayed["corridor"][-1]["position_m"], body["position"])
        body["velocity_mps"] = [(b-a)*60 for a, b in zip(body["position"], dest)]
        moved = self.invoke("world.stream", a, dict(tick=4, sources=[], bodies=[body]))
        self.assertEqual([("guard", "1,0")], [(s["entity_id"], s["owner_cell"]) for s in moved["bodies"]])
        self.assertEqual(["1", "0", "0"], moved["bodies"][0]["position"]["cell"])
        self.assertEqual(before["corridor"], self.path(b, tick=2, **world)["corridor"])


if __name__ == "__main__":
    unittest.main()
