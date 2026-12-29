"""M09-A03　以解析接觸角度驗證固定軸箱體掃掠，保留原生請求供複查。"""
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.test_m9 import EXE, Physics


BALL = dict(kind="sphere", radius_m=.05)
DOOR = dict(kind="box", half_m=[1, .01, .01], offset_m=[1, 0, 0])
TARGET = math.acos(.06 / 1.5)
DT = 1 / 60
records = []


def sweep(name="hinge", axis=(0, 1, 0), angle=math.tau, **options):
    query = dict(query_id=name, kind="sweep", mode="all", shape=DOOR, duration_s=DT,
                 origin_m=[0] * 3, delta_m=[0] * 3, rotation_axis_world=axis, angle_rad=angle)
    query.update(options)
    return query


def body(center, shape=BALL, name="target"):
    return dict(entity_id=name, position_m=center, shape=shape)


def yaw(point, angle):
    x, y, z = point
    return [math.cos(angle)*x - math.sin(angle)*y, math.sin(angle)*x + math.cos(angle)*y, z]


class RotationTests(unittest.TestCase):
    def check(self, sim, q, angle, point=None, normal=None):
        result, = sim.query(queries=[q])["results"]
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["initial_touch"], [])
        hit, = result["hits"]
        self.assertEqual(hit["entity_id"], "target")
        expected = angle / abs(q["angle_rad"]) * DT
        lo, hi = hit["time_interval_s"]
        self.assertLessEqual(lo, expected)
        self.assertGreaterEqual(hi, expected)
        self.assertLessEqual(hi - lo, 1e-11)
        self.assertAlmostEqual(hit["fraction"] * abs(q["angle_rad"]), angle, delta=1e-6)
        self.assertAlmostEqual(math.hypot(*hit["normal"]), 1, delta=1e-12)
        if point is not None:
            self.assertLess(math.dist(point, hit["point_m"]), 1e-7)
        if normal is not None:
            self.assertLess(math.dist(normal, hit["normal"]), 1e-7)
        self.assertAlmostEqual(result["motion"]["turns"], q["angle_rad"] / math.tau)
        self.assertAlmostEqual(math.hypot(*result["motion"]["rotation_axis_world"]), 1)
        records.append(dict(case=q["query_id"], expected_angle_rad=angle, hit=hit,
                            motion=result["motion"]))
        return result

    def test_principal_axes(self):
        for key, axis, start, center, angle in (
            ("x", [1, 0, 0], math.pi/2, [0, 0, 1.5], math.tau),
            ("y", [0, 3, 0], 0, [0, 0, -1.5], math.tau),
            ("z", [0, 0, 1], 0, [0, 1.5, 0], math.tau),
            ("reverse", [0, 1, 0], 0, [0, 0, 1.5], -math.tau),
            ("two_turns", [0, -1, 0], 0, [0, 0, -1.5], -2*math.tau),
        ):
            with self.subTest(axis=key), Physics() as sim:
                sim.configure(bodies=[body(center)])
                self.check(sim, sweep(key, axis, angle, yaw_rad=start), TARGET)

    def test_oblique_axis_translating_pivot(self):
        # Pivot displacement is parallel to the (1,2,2) axis. At a quarter
        # turn the sphere is exactly .05 m beyond the +Y face in box space.
        # For smaller angles the local y-coordinate is strictly greater.
        def quarter(p):
            x, y, z = p
            return [(x-4*y+8*z)/9,
                    (8*x+4*y+z)/9, (-4*x+7*y+4*z)/9]
        start = .37
        axis = yaw([1, 2, 2], start)
        delta = [v*.8 for v in axis]
        def world(p):
            return [a+b*.25 for a, b in zip(yaw(quarter(p), start), delta)]
        with Physics() as sim:
            sim.configure(bodies=[body(world([1.5, .06, 0]))])
            self.check(sim, sweep("oblique", axis, delta_m=delta, yaw_rad=start), math.pi/2,
                       world([1.5, .01, 0]), yaw(quarter([0, -1, 0]), start))

    def test_shapes(self):
        angle = math.acos(.01 / math.hypot(1.45, .05)) - math.atan2(.05, 1.45)
        for key, shape, pos, expected in (
            ("box", dict(kind="box", half_m=[.05]*3), [0, 0, -1.5], angle),
            ("triangle", dict(kind="static_mesh", triangles=[
                [[.05, 0, -1.45], [-.4, -.2, -1.45], [-.4, .2, -1.45]]]), [0]*3, angle),
            ("capsule", dict(kind="capsule", half_height_m=.2, radius_m=.05),
             [0, 0, -1.5], math.acos(.06/1.3)),
        ):
            with self.subTest(shape=key), Physics() as sim:
                sim.configure(bodies=[body(pos, shape)])
                result = self.check(sim, sweep(key), expected)
                if key != "capsule":
                    x, y, z = result["hits"][0]["point_m"]
                    self.assertAlmostEqual(x, .05, delta=1e-7)
                    self.assertAlmostEqual(z, -1.45, delta=1e-7)
                    self.assertLessEqual(abs(y), .0100001)

    def test_leave_then_reenter(self):
        with Physics() as sim:
            sim.configure(bodies=[body([1.5, 0, .06])])
            q = sweep("reenter")
            result, = sim.query(queries=[q])["results"]
            touch, = result["initial_touch"]
            self.assertEqual(touch["time_s"], 0)
            hit, = result["hits"]
            target = math.tau - 2 * math.atan2(.06, 1.5)
            lo, hi = hit["time_interval_s"]
            self.assertLessEqual(lo, target / math.tau * DT)
            self.assertGreaterEqual(hi, target / math.tau * DT)
            self.assertAlmostEqual(hit["fraction"] * math.tau, target, delta=1e-6)
            records.append(dict(case="reenter", expected_angle_rad=target, hit=hit,
                                motion=result["motion"]))

    def test_simultaneous_spheres(self):
        with Physics() as sim:
            sim.configure(bodies=[body([0, .005, -1.5], name="right"),
                                  body([0, -.005, -1.5], name="left")])
            q = sweep("pair")
            answer, = sim.query(queries=[q])["results"]
            self.assertEqual([h["entity_id"] for h in answer["hits"]], ["left", "right"])
            self.assertEqual(answer["hits"][0]["time_s"], answer["hits"][1]["time_s"])
            for hit in answer["hits"]:
                self.assertAlmostEqual(hit["fraction"] * math.tau, TARGET, delta=1e-6)
            q["mode"] = "closest"
            chosen, = sim.query(queries=[q])["results"]
            self.assertEqual(chosen["hits"], answer["hits"][:1])

    def test_misses_and_budget(self):
        with Physics() as sim:
            initial = sim.configure(bodies=[body([0, 0, -1.5]), body([1.6, 0, -1.6], name="far"),
                                            body([0, .06001, -1.5], name="clear")])
            result = self.check(sim, sweep("mixed"), TARGET)
            outside, = sim.query(queries=[sweep()], exclude=["target"])["results"]
            self.assertIs(outside["hit"], False)
            for query, error in (
                (sweep(budget=1), "PHYSICS_UNRESOLVED"),
                (sweep(axis=[0]*3), "INVALID_ARGUMENT"),
                (sweep(axis=[0, 1]), "INVALID_ARGUMENT"),
                (sweep(axis=[True, 1, 0]), "INVALID_ARGUMENT"),
                (sweep(shape=BALL), "CAPABILITY_UNAVAILABLE"),
            ):
                with self.assertRaisesRegex(RuntimeError, error):
                    sim.query(queries=[query])
            self.assertEqual(sim.query(queries=[sweep("mixed")])["results"][0], result)
            after = sim.inspect()
            self.assertEqual((after["digest"], after["tick"], after["events"]),
                             (initial["digest"], 0, []))


if __name__ == "__main__":
    if not EXE.is_file():
        sys.exit("Set B3D_M9_EXE to a built physics host")
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(RotationTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful() or result.skipped:
        sys.exit(1)
    backend = os.environ.get("M9_BACKEND", "sweep")
    print(json.dumps(dict(case="M09-A03", backend=backend, executable=sha256(EXE.read_bytes()).hexdigest(),
                          records=records), indent=2))
