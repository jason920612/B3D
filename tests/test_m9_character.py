"""M09-A04。透過原生步進檢查膠囊、支撐轉換與推力帳。"""
import math
import unittest

from tests.test_m9 import Physics


def box(name, center, half, **options):
    return dict(entity_id=name, position_m=center, shape=dict(kind="box", half_m=half), **options)


def player(x=0):
    return dict(entity_id="player", position_m=[x, 0, .9], controller="character",
                settings=dict(speed_mps=4, step_m=.25, slope_deg=45, jump_mps=5))


def hero(world):
    return next(body for body in world["bodies"] if body["entity_id"] == "player")


def walk(ticks, **extra):
    return dict(kind="character", entity_id="player", move=[1, 0], duration_ticks=ticks, **extra)


class CharacterTests(unittest.TestCase):
    def setUp(self):
        self.floor = box("floor", [0, 0, -.5], [10, 3, .5])

    def traverse(self, obstacles, ticks=30):
        with Physics() as sim:
            sim.configure(bodies=[player(), self.floor, *obstacles])
            return hero(sim.step(ticks=ticks, intents=[walk(ticks)]))

    def test_step_and_ceiling(self):
        for height, ceiling in ((.20, False), (.30, False), (.20, True)):
            with self.subTest(height=height, ceiling=ceiling):
                boxes = [box("step", [2, 0, height/2], [1, 2, height/2])]
                if ceiling:
                    boxes.append(box("ceiling", [1.5, 0, 2], [2, 2, .1]))
                result = self.traverse(boxes)
                x, _, z = result["position_m"]
                if height <= .25 and not ceiling:
                    self.assertAlmostEqual(x, 2, places=5)
                    self.assertAlmostEqual(z, .9+height, places=5)
                    self.assertEqual(result["control"]["support_id"], "step")
                else:
                    self.assertLess(x, 1)
                    self.assertLessEqual(z+.9, 1.9+1e-6)
                self.assertTrue(result["control"]["grounded"])

    def test_slope_limit(self):
        for angle in (35, 55):
            with self.subTest(angle=angle):
                gradient = math.tan(math.radians(angle))
                vertices = [[1, -2, 0], [4, -2, 3*gradient], [4, 2, 3*gradient], [1, 2, 0]]
                ramp = dict(entity_id="ramp", position_m=[0, 0, 0],
                            shape=dict(kind="static_mesh",
                                       triangles=[vertices[:3], [vertices[0], *vertices[2:]]]))
                result = self.traverse([ramp])
                x, _, z = result["position_m"]
                if angle < 45:
                    self.assertGreater(x, 1.8)
                    self.assertAlmostEqual(z, .6+.3*math.hypot(1, gradient)+(x-1)*gradient, places=5)
                    self.assertEqual(result["control"]["support_id"], "ramp")
                else:
                    self.assertLess(x, 1)
                    self.assertAlmostEqual(z, .9, places=5)

    def test_platform_jump(self):
        platform = box("platform", [0, 0, -.5], [10, 3, .5], mode="kinematic",
                       velocity_mps=[2, 0, 0])
        with Physics() as sim:
            sim.configure(bodies=[player(), platform])
            standing = hero(sim.step())
            self.assertEqual(standing["control"]["support_id"], "platform")
            self.assertAlmostEqual(standing["position_m"][0], 2/60)
            jumping = dict(kind="character", entity_id="player", source="tester", sequence=12, tick=2,
                           jump=True, duration_ticks=72)
            for _ in range(2):
                sim.step(ticks=0, intents=[jumping])
            start = hero(sim.step())
            self.assertTrue(start["control"]["jumped"])
            self.assertFalse(start["control"]["grounded"])
            self.assertAlmostEqual(start["velocity_mps"][0], 2, delta=.02)
            self.assertEqual(start["control"]["energy"]["push_work_j"], 0)
            flight = hero(sim.step(ticks=15))
            self.assertAlmostEqual(flight["velocity_mps"][0], 2, delta=.02)
            self.assertFalse(flight["control"]["jumped"])
            end = hero(sim.step(ticks=56))
            self.assertTrue(end["control"]["grounded"])
            self.assertAlmostEqual(end["position_m"][2], .9, places=5)
            self.assertEqual(end["control"]["jump_sequences"]["tester"], 12)

    def test_root_motion_and_push(self):
        wall = box("wall", [1, 0, 1], [.1, 1, 1])
        with Physics() as sim:
            sim.configure(bodies=[player(), self.floor, wall])
            root = dict(kind="character", entity_id="player", root_delta=[2, 0, 0])
            result = hero(sim.step(intents=[root]))
            self.assertAlmostEqual(result["control"]["applied_delta"][0], .6)
            self.assertAlmostEqual(result["control"]["blocked_delta"][0], 1.4)
        crate = box("crate", [.8, 0, .5], [.5, .5, .5], mode="dynamic", mass_kg=10)
        with Physics() as sim:
            sim.configure(bodies=[player(), self.floor, crate])
            control = hero(sim.step(intents=[walk(1)]))["control"]
            impulse = control["external_impulse_ns"][0]
            self.assertGreater(impulse, 0)
            self.assertLessEqual(impulse, 160/60)
            self.assertAlmostEqual(control["energy"]["push_work_j"], impulse**2/20)
