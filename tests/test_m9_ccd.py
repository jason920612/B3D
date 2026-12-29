"""M09-A02、M09-A03。以同一公開掃掠介面檢查薄牆、整圈旋轉和預算耗盡。"""
import math
import unittest

from tests.test_m9 import Physics


DT = 1 / 60
BALL = dict(kind="sphere", radius_m=.05)
WALL = dict(entity_id="wall", position_m=[.005, 0, 0],
            shape=dict(kind="box", half_m=[.005, 1, 1]))


def sweep(name, origin, shape=BALL, delta=(2, 0, 0), **extra):
    return dict(query_id=name, kind="sweep", mode="closest", shape=shape, origin_m=origin,
                delta_m=delta, duration_s=DT, **extra)


def door(**extra):
    return sweep("door", [0, 0, 0], shape=dict(kind="box", half_m=[1, .01, .5],
                                             offset_m=[1, 0, 0]),
                 delta=[0, 0, 0], angle_rad=math.tau, **extra)


class CcdTests(unittest.TestCase):
    def test_projectile_step(self):
        for backend in ("sweep", "reference", "block"):
            for speed in (0, -30):
                with self.subTest(backend=backend, speed=speed), Physics() as sim:
                    wall = dict(WALL, mode="kinematic", velocity_mps=[speed, 0, 0])
                    ball = dict(entity_id="projectile", mode="dynamic", shape=BALL,
                                velocity_mps=[120, 0, 0], position_m=[-1, 0, 0])
                    sim.configure(backend=backend, bodies=[ball, wall], gravity_mps2=[0]*3)
                    world = sim.step()
                    event = world["events"][0]
                    target = .95 / (120 - speed)
                    self.assertAlmostEqual(event["time_s"], target, places=8)
                    self.assertAlmostEqual(event["point_m"][0], target*speed, places=8)
                    ball = world["bodies"][0]
                    self.assertAlmostEqual(ball["position_m"][0], -.05 + speed*DT, places=8)
                    self.assertAlmostEqual(ball["velocity_mps"][0], speed, places=8)

    def test_rotating_sensor_and_failed_step(self):
        for backend in ("sweep", "reference", "block"):
            for budget in (1, 128):
                with self.subTest(backend=backend, budget=budget), Physics() as sim:
                    sensor = dict(entity_id="door", mode="kinematic", response="sensor",
                                  shape=door()["shape"], angular_velocity_radps=[0, 0, math.tau / DT])
                    ball = dict(entity_id="target", position_m=[0, 1.5, 0], shape=BALL)
                    initial = sim.configure(backend=backend, bodies=[sensor, ball], budget=budget)
                    if budget == 1:
                        with self.assertRaisesRegex(RuntimeError, "PHYSICS_UNRESOLVED"):
                            sim.step()
                        result = sim.inspect()
                        self.assertEqual(result["tick"], 0)
                        self.assertEqual(result["events"], [])
                        self.assertEqual(result["digest"], initial["digest"])
                    else:
                        events = sim.step()["events"]
                        self.assertEqual([e["kind"] for e in events], ["trigger.enter", "trigger.exit"])
                        angle = math.acos(.06 / 1.5)
                        self.assertAlmostEqual(events[0]["time_s"] / DT * math.tau, angle, delta=.001)
                        self.assertAlmostEqual(events[1]["time_s"] / DT * math.tau, math.pi-angle, delta=.001)

    def assert_first(self, result, target):
        self.assertEqual(result["status"], "complete")
        self.assertTrue(result["hit"])
        hit, = result["hits"]
        lo, hi = hit["time_interval_s"]
        self.assertLessEqual(lo, target)
        self.assertGreaterEqual(hi, target)
        self.assertLessEqual(hi-lo, 1e-6)
        return hit

    def test_thin_wall(self):
        with Physics() as sim:
            sim.configure(bodies=[WALL], gravity_mps2=[0, 0, 0])
            direct, miss, corner, gap = sim.query(queries=[
                sweep("direct", [-1, 0, 0]),
                sweep("miss", [-1, 1.05001, 0]),
                sweep("edge", [-1, 1.04, 0]),
                sweep("parallel", [-.05000001, -1, 0], delta=[0, 2, 0])
            ])["results"]
            hit = self.assert_first(direct, .95 / 120)
            self.assertAlmostEqual(hit["point_m"][0], 0, places=8)
            self.assertAlmostEqual(hit["normal"][0], -1, places=8)
            self.assert_first(corner, .97 / 120)
            for result in (miss, gap):
                self.assertIs(result["hit"], False)
                self.assertEqual(result["initial_touch"], [])

    def test_rotation(self):
        with Physics() as sim:
            sim.configure(bodies=[
                dict(entity_id="inside", position_m=[0, 1.5, 0], shape=BALL),
                dict(entity_id="outside", position_m=[1.6, 1.6, 0], shape=BALL)
            ])
            result, = sim.query(queries=[door()])["results"]
            target = math.acos(.06 / 1.5)
            hit = self.assert_first(result, target / math.tau * DT)
            self.assertAlmostEqual(hit["fraction"] * math.tau, target, delta=.001)
            self.assertEqual(hit["entity_id"], "inside")
            outside, = sim.query(exclude=["inside"], queries=[door()])["results"]
            self.assertIs(outside["hit"], False)
            before = sim.query(queries=[door()])
            with self.assertRaisesRegex(RuntimeError, "PHYSICS_UNRESOLVED"):
                sim.query(queries=[door(budget=1)])
            self.assertEqual(sim.query(queries=[door()]), before)

    def test_mesh_separates_initial_touch_and_later_blocker(self):
        mesh = dict(entity_id="room", position_m=[0, 0, 0], shape=dict(kind="static_mesh",
                    triangles=[[[-3, -2, 0], [3, -2, 0], [0, 4, 0]],
                               [[0, -2, 0], [0, 2, 0], [0, 0, 3]]]))
        with Physics() as sim:
            sim.configure(bodies=[mesh])
            results = sim.query(queries=[
                sweep("slide", [-1, 0, .05]),
                sweep("leave", [-1, 0, .05], delta=[2, 0, 1]),
                sweep("capsule", [-1, 0, .45], shape=dict(kind="capsule", radius_m=.05,
                                                         half_height_m=.4))
            ])["results"]
            for result in results:
                hit = self.assert_first(result, .95 / 120)
                self.assertEqual(hit["primitive_id"], 1)
                self.assertEqual([x["primitive_id"] for x in result["initial_touch"]], [0])

    def test_box_against_mesh(self):
        mesh = dict(entity_id="floor", shape=dict(kind="static_mesh",
                    triangles=[[[-4, -4, 0], [4, -4, 0], [0, 4, 0]]]))
        shape = dict(kind="box", half_m=[.3, .2, .1])
        with Physics() as sim:
            sim.configure(bodies=[mesh])
            results = sim.query(queries=[
                sweep("fall", [0, 0, 1], shape, [0, 0, -2]),
                sweep("spin", [0, 0, 1], shape, [0, 0, -2], angle_rad=.05)
            ])["results"]
            for result in results:
                hit = self.assert_first(result, .9 / 120)
                self.assertAlmostEqual(hit["normal"][2], 1)
