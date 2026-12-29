"""M09-A06。對固定快照驗證射線、體積和分區查詢。"""
import math
import unittest

from tests.test_m9 import Physics


def ray(name, mode="all", **changes):
    data = dict(query_id=name, kind="ray", mode=mode, origin_m=[0, 0, 0],
                direction=[1, 0, 0], t_min_m=0, t_max_m=10)
    return {**data, **changes}


def sphere(name, x, **kwargs):
    return dict(entity_id=name, position_m=[x, 0, 0], shape=dict(kind="sphere", radius_m=1),
                **kwargs)


class QueryTests(unittest.TestCase):
    def test_historical_geometry(self):
        with Physics() as sim:
            sim.configure(bodies=[sphere("lift", 3, mode="kinematic", velocity_mps=[2, 0, 0])])
            sim.step(ticks=30)
            for tick, expected in ((30, 3), (15, 2.5), (0, 2)):
                result = sim.query(tick=tick, queries=[ray("history", "closest")])
                self.assertEqual(result["tick"], tick)
                self.assertAlmostEqual(result["results"][0]["hits"][0]["t_m"], expected)
            with self.assertRaisesRegex(RuntimeError, "NOT_FOUND"):
                sim.query(tick=31, queries=[ray("future")])

    def test_partitions_and_order(self):
        parts = [dict(partition_id="west", loaded=True, min_m=[-2, -2, -2], max_m=[4, 2, 2]),
                 dict(partition_id="east", loaded=True, min_m=[2, -2, -2], max_m=[8, 2, 2])]
        shared = dict(shape_id="round", geometry_instance_id="copy", response="query")
        bodies = [sphere("b", 3, body_id="one", partition_id="west", **shared),
                  sphere("b", 3, body_id="two", partition_id="east", **shared),
                  sphere("a", 3, partition_id="east", response="query")]
        requests = [ray("ties"), ray("pick", "closest"), ray("exists", "any")]
        with Physics() as sim:
            sim.configure(bodies=bodies, partitions=parts)
            all_hits, pick, exists = sim.query(queries=requests)["results"]
            self.assertEqual([(h["entity_id"], h["t_m"], h["root"]) for h in all_hits["hits"]],
                             [("a", 2, 0), ("b", 2, 0), ("a", 4, 1), ("b", 4, 1)])
            self.assertEqual(pick["hits"][0]["entity_id"], "a")
            self.assertTrue(exists["coverage"]["complete"])
        parts[1]["loaded"] = False
        with Physics() as sim:
            sim.configure(bodies=bodies, partitions=parts)
            all_hits, pick, exists = sim.query(queries=requests)["results"]
            self.assertEqual(pick["status"], "unknown")
            self.assertEqual(pick["hits"], [])
            self.assertIsNone(pick["hit"])
            self.assertFalse(all_hits["complete"])
            self.assertTrue(exists["hit"])
            self.assertFalse(exists["coverage"]["complete"])
            self.assertEqual(exists["coverage"]["missing"][0]["partition_id"], "east")
            unseen = sim.query(queries=[ray("miss", "any")], exclude=["b"])["results"][0]
            self.assertIsNone(unseen["hit"])
        parts[1]["min_m"][0] = 3
        with Physics() as sim:
            sim.configure(bodies=[bodies[0]], partitions=parts)
            closest, all_hits = sim.query(queries=requests[:2][::-1])["results"]
            self.assertEqual(closest["status"], "complete")
            self.assertFalse(closest["coverage"]["complete"])
            self.assertEqual(closest["hits"][0]["t_m"], 2)
            self.assertEqual(all_hits["status"], "unknown")

    def test_capsule_and_two_way_mask(self):
        capsule = dict(entity_id="actor", position_m=[2, 0, 0], layer=2, mask=4,
                       shape=dict(kind="capsule", radius_m=.5, half_height_m=1))
        hidden = sphere("hidden", 5, layer=2, mask=1)
        channels = dict(sight=dict(mask=2, layer=4))
        with Physics() as sim:
            sim.configure(bodies=[capsule, hidden, sphere("other", 8, layer=1)], channels=channels)
            side, caps, tangent = sim.query(channel="sight", queries=[
                ray("side"), ray("caps", origin_m=[2, 0, -3], direction=[0, 0, 2]),
                ray("tangent", origin_m=[0, .5, 0])])["results"]
            self.assertEqual([h["t_m"] for h in side["hits"]], [1.5, 2.5])
            self.assertEqual([h["t_m"] for h in caps["hits"]], [1.5, 4.5])
            self.assertEqual(len(tangent["hits"]), 1)
            self.assertTrue(tangent["hits"][0]["tangent"])

    def test_distance_and_endpoints(self):
        wall = dict(entity_id="wall", position_m=[7, 0, 0], shape=dict(kind="box", half_m=[1, 2, 2]))
        near = [math.nextafter(6., 0.), 6., math.nextafter(6., math.inf)]
        requests = [ray(str(i), direction=[1e300, 0, -0.0], t_max_m=t) for i, t in enumerate(near)]
        requests += [ray("exit", origin_m=[7, 0, 0]), ray("along", origin_m=[0, 2, 0])]
        with Physics() as sim:
            sim.configure(bodies=[wall])
            rows = sim.query(queries=requests)["results"]
            self.assertEqual([row["hit"] for row in rows[:3]], [False, True, True])
            self.assertEqual(rows[1]["hits"][0]["point_m"], [6, 0, 0])
            self.assertEqual(rows[1]["hits"][0]["normal"], [-1, 0, 0])
            self.assertEqual(rows[3]["initial_inside"][0]["entity_id"], "wall")
            self.assertEqual(rows[3]["hits"][0]["t_m"], 1)
            self.assertEqual(rows[4]["hits"][0]["coplanar_interval_m"], [6, 8])
            with self.assertRaisesRegex(RuntimeError, "INVALID_ARGUMENT"):
                sim.query(queries=[ray("zero", direction=[0, 0, 0])])

    def test_shared_edge_and_coplanar(self):
        a, b, c, d = [1, -1, -1], [1, 1, -1], [1, 1, 1], [1, -1, 1]
        mesh = dict(entity_id="surface", shape=dict(kind="static_mesh", triangles=[[a, b, c], [c, d, a]]))
        with Physics() as sim:
            sim.configure(bodies=[mesh])
            hits, along = sim.query(queries=[ray("edge"),
                ray("along", origin_m=[1, -2, 0], direction=[0, 1, 0])])["results"]
            self.assertEqual([h["primitive_id"] for h in hits["hits"]], [0, 1])
            self.assertEqual([h["coplanar_interval_m"] for h in along["hits"]], [[1, 2], [2, 3]])

    def test_sweep_separating_initial_touch(self):
        with Physics() as sim:
            sim.configure(bodies=[sphere("left", -1.25), sphere("right", 3)])
            request = dict(mode="all", origin_m=[0, 0, 0], shape=dict(kind="sphere", radius_m=.25))
            overlap, sweep = sim.query(queries=[
                dict(**request, query_id="start", kind="overlap"),
                dict(**request, query_id="move", kind="sweep", delta_m=[3.5, 0, 0])])["results"]
            self.assertEqual(overlap["hits"][0]["entity_id"], "left")
            self.assertEqual(sweep["initial_touch"][0]["entity_id"], "left")
            self.assertEqual([h["entity_id"] for h in sweep["hits"]], ["right"])
            self.assertAlmostEqual(sweep["hits"][0]["fraction"], .5)
