"""M09-A01 energy and three-axis momentum using isolated native instances."""
import json
import math
import unittest

from tests.test_m9 import Physics
from tests.test_m9_solver import sphere

ZERO = [0, 0, 0]


def touching(direction=1, reverse=False, overlap=0):
    return [sphere(name, direction*x, direction*v, 1) for name, x, v in
            zip("cba" if reverse else "abc", [-1, 0, 1-overlap], [3, 1, 2])]


class EnergyTests(unittest.TestCase):
    def assert_vector(self, got, expected):
        self.assertLessEqual(math.dist(got, expected), 1e-8, (got, expected))

    def assert_rejected(self, sim, phase):
        before = sim.inspect()
        with self.assertRaises(RuntimeError) as error:
            sim.step(ticks=2)
        body = json.loads(str(error.exception))
        self.assertEqual(body["code"], "EXECUTION_FAILED")
        details = body["details"]
        self.assertEqual(details["reason"], "PHYSICS_UNRESOLVED")
        self.assertEqual(details["tick"], 1)
        if phase:
            self.assertEqual(details["diagnostic"], "ENERGY_GAIN")
            self.assertEqual(details["phase"], phase)
            self.assertGreater(details["gain_j"], details["limit_j"])
        after = sim.inspect()
        for key in ("tick", "digest", "revision", "events"):
            self.assertEqual(before.get(key), after.get(key), key)
        return details

    def test_incoming_then_reclosing(self):
        for backend in ("sweep", "reference", "block"):
            for direction in (1, -1):
                for reverse in (True, False):
                    with self.subTest(backend=backend, sign=direction, reverse=reverse), Physics() as sim:
                        world = touching(direction, reverse)
                        sim.configure(bodies=world[::-1] if reverse else world, backend=backend, gravity_mps2=ZERO)
                        w = sim.step()
                        ordered = sorted(w["bodies"], key=lambda b: direction*b["position_m"][0])
                        self.assert_vector([direction*b["velocity_mps"][0] for b in ordered], [1, 2, 3])
                        self.assertAlmostEqual(w["energy"]["after"]["total_j"], 7)
                        self.assertAlmostEqual(w["energy"]["residual_j"], 0)
                        self.assert_vector(w["energy"]["angular_residual"], ZERO)
                        self.assert_vector(w["energy"]["linear_residual"], ZERO)
                        begins = [e for e in w["events"] if e["kind"] == "contact.begin"]
                        self.assertEqual([e["time_s"] for e in begins], [0, 0])
                        self.assertEqual([e["normal_impulse_ns"] for e in begins], [2, 1])
                        self.assertEqual(sim.step()["energy"]["after"]["total_j"], 7)

    def test_reclosing_respects_budget(self):
        with Physics() as sim:
            sim.configure(bodies=touching(), substeps=1, gravity_mps2=ZERO)
            details = self.assert_rejected(sim, None)
            self.assertEqual(details["remaining_budget"], 0)

    def test_excess_not_hidden_by_another_island(self):
        for backend in ("sweep", "reference", "block"):
            with self.subTest(backend=backend), Physics() as sim:
                # Penetration forces the separating pair to participate in
                # the joint solve. The distant inelastic pair loses 25 J.
                bodies = touching(overlap=.001)+[sphere("d", 10, 10, 0), sphere("e", 11, 0, 0)]
                sim.configure(backend=backend, bodies=bodies, gravity_mps2=ZERO)
                details = self.assert_rejected(sim, "impulse")
                self.assertEqual(details["members"], ["a", "b", "c"])
                self.assertAlmostEqual(details["gain_j"], 1/3)
                self.assertAlmostEqual(details["limit_j"], .000701)

    def test_correction_is_not_a_power_source(self):
        with Physics() as sim:
            sim.configure(bodies=[dict(entity_id="floor", position_m=[0, 0, -.5]),
                                  dict(entity_id="box", mode="dynamic", position_m=[0, 0, .4])])
            details = self.assert_rejected(sim, "projection")
            self.assertEqual(details["members"], ["box"])
            self.assertAlmostEqual(details["gain_j"], 9.81*(.1-1e-8))

    def test_impulse_and_locked_axes(self):
        # r = (1, 2, 3), J = (2, -1, 1). r x J = (5, 5, -5).
        for kind in ("sphere", "box"):
            with self.subTest(kind=kind), Physics() as sim:
                sim.configure(gravity_mps2=ZERO, bodies=[dict(
                    entity_id="target", mode="dynamic", mass_kg=2, position_m=[1, 0, -1],
                    inertia_kg_m2=[.5]*3, shape=dict(kind=kind))])
                frame = sim.step(intents=[dict(entity_id="target", kind="impulse",
                                               point_m=[2, 2, 2], impulse_ns=[2, -1, 1])])
                expected = [10, 10, -10] if kind == "sphere" else [0, 0, -10]
                work = 76.5 if kind == "sphere" else 26.5
                restraint = ZERO if kind == "sphere" else [-5, -5, 0]
                self.assert_vector(frame["bodies"][0]["angular_velocity_radps"], expected)
                energy = frame["energy"]
                self.assert_vector(energy["restraint_angular_impulse_nms"], restraint)
                self.assert_vector(energy["angular_residual"], ZERO)
                self.assert_vector(energy["linear_residual"], ZERO)
                self.assertAlmostEqual(energy["external_work_j"], work)
                self.assertAlmostEqual(energy["after"]["total_j"], work)
                nxt = sim.step(ticks=7)["energy"]
                self.assert_vector(nxt["angular_residual"], ZERO)
                self.assertAlmostEqual(nxt["after"]["total_j"], work)

    def test_rolling_generated_inertia_and_contact_couple(self):
        with Physics() as sim:
            sim.configure(gravity_mps2=ZERO, bodies=[
                dict(entity_id="ball", mode="dynamic", mass_kg=3, friction=.5, position_m=[0, 0, .45],
                     velocity_mps=[1, 1, -1], shape=dict(kind="sphere", radius_m=.45)),
                dict(entity_id="road", mode="dynamic", mass_kg=5, friction=.5, position_m=[0, 0, -.5])])
            w = sim.step()
            ball = w["bodies"][0]
            self.assertGreater(math.hypot(*ball["angular_velocity_radps"][:2]), 0)
            self.assertGreater(math.hypot(*w["energy"]["restraint_angular_impulse_nms"]), 0)
            self.assert_vector(w["energy"]["linear_residual"], ZERO)
            self.assert_vector(w["energy"]["angular_residual"], ZERO)
            self.assertAlmostEqual(w["energy"]["residual_j"], 0)

    def test_parallel_failure_is_local(self):
        with Physics() as sim:
            sim.configure(gravity_mps2=ZERO, bodies=touching(overlap=.001))
            sim.configure(targets=["good"], gravity_mps2=ZERO, bodies=touching())
            with self.assertRaisesRegex(RuntimeError, "PARTIAL"):
                sim.step(targets=["island", "good"])
            self.assertEqual(sim.inspect()["tick"], 0)
            w = sim.inspect(targets=["good"])
            self.assertEqual(w["tick"], 1)
            self.assertAlmostEqual(w["energy"]["after"]["total_j"], 7)

    def test_roll_outside_capability(self):
        with Physics() as sim:
            b = sphere("b", 0, 0, 0, inertia_kg_m2=[1, 1.5, 2])
            with self.assertRaisesRegex(RuntimeError, "CAPABILITY_UNAVAILABLE"):
                sim.configure(bodies=[dict(b, angular_velocity_radps=[1, 0, 0])])
            sim.configure(bodies=[b], gravity_mps2=ZERO)
            with self.assertRaisesRegex(RuntimeError, "CAPABILITY_UNAVAILABLE"):
                sim.step(intents=[dict(entity_id="b", kind="impulse", point_m=[0, 1, 0], impulse_ns=[0, 0, 1])])
            self.assertEqual(sim.inspect()["tick"], 0)

    def test_kinematic_support_can_add_energy(self):
        with Physics() as sim:
            sim.configure(gravity_mps2=ZERO, bodies=[
                dict(entity_id="pusher", mode="kinematic", position_m=[-1, 0, 0], velocity_mps=[2, 0, 0]),
                sphere("sphere", 0, 0, 0)])
            energy = sim.step()["energy"]
            self.assertAlmostEqual(energy["after"]["total_j"], 2)
            self.assertAlmostEqual(energy["platform_work_j"], 4)
            self.assertAlmostEqual(energy["impact_loss_j"], 2)
            self.assertAlmostEqual(energy["residual_j"], 0)
