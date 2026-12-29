"""M09-A07 獨立解析對照。所有案例明確要求 block，不借用 PGS 當真值。"""
import json
import math
import unittest

from tests.test_m9 import Physics
from tests.test_m9_solver import sphere


def chain(rows):
    # 相鄰速度差均為 -1，質心不動。塑性衝擊後每顆球都應靜止。
    return [sphere(f"b{i:03}", i, rows/2-i, 0) for i in range(rows+1)]


class BlockTests(unittest.TestCase):
    def check_vector(self, actual, expected):
        self.assertLessEqual(math.dist(actual, expected), 1e-6, (actual, expected))

    def solve(self, bodies):
        with Physics() as sim:
            sim.configure(backend="block", bodies=bodies, gravity_mps2=[0]*3)
            w = sim.step()
        stats = w["stats"]
        self.assertEqual(stats["solver_id"], "block.ldlt.1")
        self.assertEqual(stats["solver_fallbacks"], 0)
        self.assertGreater(stats["factorization_count"], 0)
        for name in ("worst_gap_mps", "cone_excess_ns", "complementarity_j"):
            self.assertLessEqual(abs(stats[name]), 1e-6, name)
        return w

    def rejected(self, bodies, code):
        with Physics() as sim:
            sim.configure(backend="block", bodies=bodies, gravity_mps2=[0]*3)
            before = sim.inspect()
            with self.assertRaises(RuntimeError) as caught:
                sim.step()
            error = json.loads(str(caught.exception))
            self.assertEqual(error["code"], code)
            if code == "EXECUTION_FAILED":
                self.assertEqual(error["details"]["reason"], "PHYSICS_UNRESOLVED")
            after = sim.inspect()
            for key in ("tick", "events", "contacts", "digest"):
                self.assertEqual(before[key], after[key], key)
            with self.assertRaisesRegex(RuntimeError, "NOT_FOUND"):
                sim.inspect(tick=1)

    def test_three_body_impulses(self):
        # W=[[2,-1],[-1,2]]。塑性案第二列初速為零，第一列衝量會使它閉合。
        for e, initial, final, impulses, loss in (
            (0, [2, 0, 0], [2/3]*3, [4/3, 2/3], 4/3),
            (1, [1, 0, -1], [-1, 0, 1], [2, 2], 0),
        ):
            with self.subTest(restitution=e):
                w = self.solve([sphere(name, i, initial[i], e) for i, name in enumerate("abc")])
                bodies = {b["entity_id"]: b for b in w["bodies"]}
                for name, vx in zip("abc", final):
                    self.check_vector(bodies[name]["velocity_mps"], [vx, 0, 0])
                events = [ev for ev in w["events"] if ev["kind"] == "contact.begin"]
                self.assertEqual(len(events), 2)
                by_pair = {tuple(ev["pair"]): ev["normal_impulse_ns"] for ev in events}
                self.check_vector([by_pair["a", "b"], by_pair["b", "c"]], impulses)
                energy = w["energy"]
                self.check_vector(energy["linear_residual"], [0]*3)
                self.assertAlmostEqual(energy["before"]["total_j"]-energy["after"]["total_j"],
                                       loss, delta=1e-6)
                if e == 0:
                    self.assertGreater(w["stats"]["active_add"], 0)

    def test_wedge_releases_constraint(self):
        # 兩外法向分別為 (1,0) 和 (1/2,√3/2)。解兩個等式會得到負的第二衝量。
        # 互補解 λ=(1,0)，分離速度 (0,.3)。
        vy = .6/math.sqrt(3)
        walls = [dict(entity_id=name, position_m=[-math.cos(a), -math.sin(a), 0],
                      yaw_rad=a, friction=0, shape=dict(kind="box", half_m=[.5, 2, 2]))
                 for name, a in (("a", 0), ("b", math.pi/3))]
        ball = sphere("c", 0, -1, 0)
        ball["velocity_mps"][1] = vy
        w = self.solve(walls+[ball])
        self.assertGreater(w["stats"]["active_remove"], 0)
        self.check_vector(next(b for b in w["bodies"] if b["entity_id"] == "c")["velocity_mps"],
                          [0, vy, 0])
        impulses = {tuple(ev["pair"]): ev["normal_impulse_ns"]
                    for ev in w["events"] if ev["kind"] == "contact.begin"}
        self.check_vector([impulses["a", "c"], impulses["b", "c"]], [1, 0])

    def test_anisotropic_coulomb_boundary(self):
        # 恰在 1/60 s 相撞，避免步內再旋轉。法向衝量 15/8，摩擦半徑 1。
        # K=diag(2,3)，(K+I)t=−u 得 t=(−.6,−.8)，不能等比縮放自由解。
        floor = dict(entity_id="a", position_m=[0, 0, -.5], friction=8/15,
                     shape=dict(kind="box", half_m=[5, 5, .5]))
        box = dict(entity_id="b", mode="dynamic", mass_kg=1, friction=8/15,
                   shape=dict(kind="box", half_m=[.5]*3), orientation_xyzw=[0, 0, 0, 1],
                   velocity_mps=[1.8, 3.2, -15/8], position_m=[0, 0, .5+1/32],
                   inertia_kg_m2=[.125, .25, .25])
        w = self.solve([floor, box])
        b = next(b for b in w["bodies"] if b["entity_id"] == "b")
        self.check_vector(b["velocity_mps"], [1.2, 2.4, 0])
        self.check_vector(b["angular_velocity_radps"], [-3.2, 1.2, 0])
        ev, = [ev for ev in w["events"] if ev["kind"] == "contact.begin"]
        self.assertAlmostEqual(ev["time_s"], 1/60, delta=1e-9)
        self.assertAlmostEqual(ev["normal_impulse_ns"], 15/8, delta=1e-6)
        self.check_vector(ev["tangent_impulse_ns"], [-.6, -.8, 0])
        self.assertAlmostEqual(w["energy"]["after"]["total_j"], 4.42, delta=1e-6)

    def test_singular_active_set_is_atomic(self):
        walls = [dict(entity_id=name, position_m=[-1, 0, 0]) for name in ("a", "b")]
        self.rejected(walls+[sphere("c", 0, -1, 0)], "EXECUTION_FAILED")

    def test_129_islands_share_static_floor(self):
        floor = dict(entity_id="floor", position_m=[0, 0, -1],
                     shape=dict(kind="box", half_m=[130, 1, .5]))
        balls = [dict(sphere(f"b{i}", 2*i, 0, 0), velocity_mps=[0, 0, -1])
                 for i in range(-64, 65)]
        w = self.solve([floor]+balls)
        self.assertEqual(len(w["contacts"]), 129)
        for b in w["bodies"]:
            if b["entity_id"] != "floor":
                self.check_vector(b["velocity_mps"], [0]*3)

    def test_single_island_row_limit(self):
        w = self.solve(chain(128))
        self.assertEqual(len(w["contacts"]), 128)
        for b in w["bodies"]:
            self.check_vector(b["velocity_mps"], [0]*3)
        self.rejected(chain(129), "RESOURCE_EXHAUSTED")

    def test_budget_and_switch(self):
        with Physics() as sim:
            bodies = [sphere(name, x, 2 if x == 0 else 0, 0) for x, name in enumerate("abc")]
            before = sim.configure(bodies=bodies, backend="block", iterations=1, gravity_mps2=[0]*3)
            with self.assertRaisesRegex(RuntimeError, "BLOCK_ACTIVE_SET_LIMIT"):
                sim.step()
            self.assertEqual(sim.inspect()["revision"], before["revision"])

        for prior, new in [("sweep", "block"), ("block", "sweep")]:
            with self.subTest(prior=prior), Physics() as sim:
                sim.configure(bodies=[dict(entity_id="floor", position_m=[0, 0, -1]),
                                      sphere("ball", 0, 0, 0)], backend=prior)
                original = sim.step()
                self.assertGreater(original["contacts"][0]["normal_impulse_ns"], 0)
                with self.assertRaisesRegex(RuntimeError, "CAPABILITY_UNAVAILABLE"):
                    sim.configure(targets=["new"], restore_from="island", tick=1, backend="missing")
                branch = sim.configure(targets=["new"], restore_from="island", tick=1, backend=new)
                self.assertEqual(branch["contacts"][0]["normal_impulse_ns"], 0)
                self.assertEqual(branch["contacts"][0]["tangent_impulse_ns"], [0]*3)
                self.assertEqual(branch["bodies"], original["bodies"])
                self.assertNotIn("stats", branch)
                self.assertEqual(sim.inspect()["digest"], original["digest"])
                self.assertEqual(sim.step(targets=["new"])["events"][0]["kind"], "contact.persist")
