"""M09-A01、A06 原生求解器。逐項檢查動量、能量、支撐與事件生命週期。"""
import math
import unittest

from tests.test_m9 import Physics


def sphere(name, x, vx, e, **extra):
    return dict(entity_id=name, mode="dynamic", position_m=[x, 0, 0],
                velocity_mps=[vx, 0, 0], mass_kg=1, restitution=e, friction=0,
                shape=dict(kind="sphere", radius_m=.5), **extra)


class SolverTests(unittest.TestCase):
    def test_elastic_inelastic_and_material_pair(self):
        for backend in ("sweep", "reference", "block"):
            for e in (1, 0, .5):
                with self.subTest(e=e, backend=backend), Physics() as sim:
                    pair = [dict(a="red", b="blue", restitution=e)] if e == .5 else []
                    bodies = [sphere("a", -1.02, 2, int(e), material_id="red"),
                              sphere("b", 0, 0, int(e), material_id="blue")]
                    sim.configure(bodies=bodies, backend=backend, gravity_mps2=[0]*3, material_pairs=pair)
                    w = sim.step(ticks=1)
                    for b, expected in zip(w["bodies"], (1-e, 1+e)):
                        self.assertAlmostEqual(b["velocity_mps"][0], expected, delta=.001)
                    energy = w["energy"]
                    self.assertAlmostEqual(energy["before"]["total_j"], 2)
                    self.assertAlmostEqual(energy["dissipation_j"], 1-e*e, delta=.000201)
                    self.assertLessEqual(abs(energy["residual_j"]), .000201)
                    self.assertLessEqual(math.hypot(*energy["linear_residual"]), .000201)
                    self.assertLessEqual(math.hypot(*energy["angular_residual"]), .000201)
                    self.assertEqual(len(energy["islands"]), 1)
                    event = w["events"][0]
                    self.assertEqual(event["kind"], "contact.begin")
                    self.assertAlmostEqual(event["time_s"], .01, places=7)
                    self.assertAlmostEqual(event["normal_impulse_ns"], 1+e)
                    self.assertEqual(event["pair"], ["a", "b"])

    def test_off_center_impulse(self):
        with Physics() as sim:
            b = sphere("a", 0, 0, 0, inertia_kg_m2=[.5]*3)
            b["mass_kg"] = 2
            sim.configure(bodies=[b], gravity_mps2=[0]*3)
            w = sim.step(ticks=1, intents=[dict(kind="impulse", entity_id="a",
                                              impulse_ns=[2, 0, 0], point_m=[0, 1, 0])])
            self.assertEqual(w["bodies"][0]["angular_velocity_radps"], [0, 0, -4])
            self.assertAlmostEqual(w["energy"]["external_work_j"], 5)
            self.assertLessEqual(math.hypot(*w["energy"]["angular_residual"]), 1e-6)

    def test_contact_with_existing_support(self):
        with Physics() as sim:
            sim.configure(bodies=[sphere("b", 0, 0, 0), sphere("a", -1.02, 2, 0),
                                  dict(entity_id="wall", position_m=[1, 0, 0])],
                          gravity_mps2=[0]*3)
            w = sim.step(ticks=1)
            for b in w["bodies"]:
                self.assertAlmostEqual(b["velocity_mps"][0], 0, places=6)
            self.assertTrue(w["energy"]["coupled"])
            self.assertLessEqual(w["energy"]["residual_j"], .000201)

    def test_trigger_crossing_one_tick(self):
        for backend in ("sweep", "reference", "block"):
            with self.subTest(backend=backend), Physics() as sim:
                sim.configure(backend=backend, bodies=[
                    dict(entity_id="door", mode="kinematic", response="sensor",
                         position_m=[-2, 0, 0], velocity_mps=[240, 0, 0]),
                    dict(entity_id="sensor-target")])
                w = sim.step(ticks=1)
                events = w["events"]
                self.assertEqual([e["kind"] for e in events], ["trigger.enter", "trigger.exit"])
                self.assertAlmostEqual(events[0]["time_s"], 1/240)
                self.assertAlmostEqual(events[1]["time_s"], 3/240)
                self.assertEqual(w["contacts"], [])
                self.assertEqual(sim.step(ticks=1)["events"], [])

    def test_hinge_limit(self):
        for backend in ("sweep", "reference", "block"):
            with self.subTest(backend=backend), Physics() as sim:
                sim.configure(backend=backend, gravity_mps2=[0]*3, bodies=[
                    dict(entity_id="frame", mask=0),
                    dict(entity_id="door", mode="dynamic", angular_velocity_radps=[0, 0, 20])],
                    joints=[dict(a="frame", b="door", kind="hinge", max_rad=.2, min_rad=-.2,
                                 motor_rad_s=20, max_torque_nm=10)])
                w = sim.step(ticks=1)
                self.assertAlmostEqual(w["joints"][0]["angle_rad"], .2, delta=math.radians(1))
                self.assertNotEqual(w["joints"][0]["limit_impulse_nms"], 0)
                w = sim.step(ticks=15)
                self.assertLessEqual(w["bodies"][1]["yaw_rad"], .2+math.radians(1))

    def test_ball_and_fixed_joint(self):
        for kind in ("ball", "fixed"):
            with self.subTest(kind=kind), Physics() as sim:
                sim.configure(gravity_mps2=[0]*3, bodies=[
                    dict(entity_id="frame", mask=0),
                    dict(entity_id="arm", mode="dynamic", velocity_mps=[3, 0, 0],
                         angular_velocity_radps=[0, 0, 1])],
                    joints=[dict(a="frame", b="arm", kind=kind)])
                arm = sim.step(ticks=30)["bodies"][1]
                self.assertAlmostEqual(arm["yaw_rad"], .5 if kind == "ball" else 0)
                self.assertLessEqual(math.hypot(*arm["position_m"]), 1e-8)

    def test_sixty_second_stack(self):
        for backend in ("sweep", "reference", "block"):
            with self.subTest(backend=backend), Physics() as sim:
                bodies = [dict(entity_id="base", mode="kinematic", position_m=[0, 0, -.5],
                               shape=dict(kind="box", half_m=[10, 10, .5]))]
                bodies.extend(dict(entity_id=f"box-{i}", mode="dynamic", position_m=[0, 0, i+.5],
                                   mass_kg=1, friction=.5) for i in range(10))
                sim.configure(backend=backend, bodies=bodies)
                start = sim.step(ticks=3000)
                finish = sim.step(ticks=600)
                frames = sim.inspect(start_tick=3001, end_tick=3600, fields=["bodies", "stats"])["frames"]
                self.assertEqual(len(frames), 600)
                for frame in frames:
                    self.assertLessEqual(frame["stats"]["max_penetration_m"], .005, frame["tick"])
                    for a, b in zip(start["bodies"][1:], frame["bodies"][1:]):
                        self.assertLessEqual(math.dist(a["position_m"], b["position_m"]), .005, frame["tick"])
                        self.assertTrue(b["sleeping"], frame["tick"])
                self.assertEqual(len(finish["contacts"]), 10)
                awake = sim.step(ticks=1, intents=[dict(kind="kinematic", entity_id="base",
                                                       velocity_mps=[.2, 0, 0])])
                self.assertFalse(any(b["sleeping"] for b in awake["bodies"][1:]))
                self.assertGreater(awake["energy"]["platform_work_j"], 0)
