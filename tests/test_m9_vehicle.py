"""M09-A05。鎖輪停距、輪形探測、牽引、動態反作用及逐輪重播。"""
import json
import math
import os
from pathlib import Path
import unittest

from tests.test_m9 import Physics


def chassis(speed=15, height=.55):
    return dict(entity_id="car", mode="dynamic", controller="vehicle", mass_kg=1200,
                inertia_kg_m2=[310, 1250, 1550], position_m=[0, 0, height],
                velocity_mps=[speed, 0, 0], shape=dict(kind="box", half_m=[1.75, .85, .22]))


def road(mu=.8, **options):
    return dict(entity_id="road", position_m=[0, 0, -.5], friction=mu,
                shape=dict(kind="box", half_m=[60, 6, .5]), **options)


def controls(ticks=1, **options):
    return [dict(kind="vehicle", entity_id="car", duration_ticks=ticks, **options)]


def car(world):
    return next(body for body in world["bodies"] if body["entity_id"] == "car")


def record(label, frames):
    """保留原始數值與按每秒 60 步播放的實測剖面，無需顯示裝置。"""
    if not os.getenv("M9_EVIDENCE_DIR"):
        return
    backend = "reference" if os.getenv("M9_BACKEND") == "reference" else "sweep"
    root = Path(os.environ["M9_EVIDENCE_DIR"]) / backend
    root.mkdir(parents=True, exist_ok=True)
    path = root / ("M09-A05-" + label)
    path.with_suffix(".json").write_text(json.dumps(frames), encoding="utf-8")
    path.with_suffix(".svg").write_text(side_view(label, frames), encoding="utf-8")


def side_view(label, frames):
    # 共用橫向比例，重力方向垂直向下，剖面只繪近側兩輪。
    def movement(values):
        points = ";".join(f"{x*23:.3f} {150-z*23:.3f}" for x, z in values)
        return (f'<animateTransform attributeName="transform" type="translate" values="{points}" '
                f'dur="{len(frames)/60:.6f}s" repeatCount="indefinite"/>')

    body = movement((f["position_m"][0], f["position_m"][2]) for f in frames)
    elements = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="-55 0 840 440">',
        '<rect x="-55" width="840" height="440" fill="#fcfcfc"/>',
        f'<text y="30">M09-A05 · {label} · 60 Hz</text>',
        '<path d="M-55 150H785" stroke="#435175"/>',
        f'<g>{body}<rect x="-40.25" y="-5.06" width="80.5" height="10.12" fill="#405088"/></g>'
    ]
    for i, dx in [(0, 1.25), (2, -1.25)]:
        wheel = movement((f["position_m"][0]+dx, f["position_m"][2]-f["control"]["wheels"][i]["travel_m"])
                         for f in frames)
        elements.append(f'<g>{wheel}<circle r="7.36" fill="#293037"/></g>')
    for i in range(4):
        y = 220+i*60
        samples = [frame["control"]["wheels"][i] for frame in frames]
        elements.append(f'<text x="-40" y="{y-4}" font-size="12">#{i}</text>')
        for key, scale, color in [("load_n", .003, "#077360"), ("longitudinal_n", .003, "#a54e11")]:
            line = " ".join(f"{720*n/(len(samples)-1):.1f},{y-s[key]*scale:.1f}"
                            for n, s in enumerate(samples))
            elements.append(f'<polyline points="{line}" stroke="{color}" fill="none"/>')
    elements.append('<text y="430">綠線為負載，橙線為縱向力，每 3 像素為 1 kN。橫軸為時間。</text></svg>')
    return "".join(elements)


class VehicleTests(unittest.TestCase):
    def test_locked_braking(self):
        distances = []
        for mu in (.8, .4):
            with self.subTest(mu=mu), Physics() as sim:
                sim.configure(bodies=[chassis(), road(mu)])
                count = math.ceil(60*15/(mu*9.81))+3
                sim.step(ticks=count, intents=controls(count, brake=1))
                frames = list(map(car, sim.inspect(start_tick=1, end_tick=count)["frames"]))
                self.assertEqual(len(frames), count)
                record("dry" if mu == .8 else "wet", frames)
                stop = next(f for f in frames if abs(f["velocity_mps"][0]) < .1)
                distance = stop["position_m"][0]
                expected = 15**2/(2*mu*9.81)
                self.assertAlmostEqual(distance, expected, delta=.1*expected)
                distances.append(distance)
                # 車輪在第一步由純滾動鎖死。輪煞與車體滑動耗散必須分帳。
                energy = [f["control"]["energy"] for f in frames]
                self.assertAlmostEqual(sum(e["brake_loss_j"] for e in energy),
                                       4*.5*1.2*(15/.32)**2, delta=.001)
                self.assertAlmostEqual(sum(e["sliding_loss_j"] for e in energy),
                                       .5*1200*15**2, delta=.001)
                for f in frames:
                    self.assertGreaterEqual(f["velocity_mps"][0], -1e-8)
                    self.assertAlmostEqual(f["position_m"][2], .55, places=6)
                    self.assertEqual(len(f["control"]["wheels"]), 4)
                    for w in f["control"]["wheels"]:
                        self.assertAlmostEqual(w["omega_rad_s"], 0)
                        self.assertAlmostEqual(w["load_n"], 1200*9.81/4)
                        self.assertLessEqual(math.hypot(w["longitudinal_n"], w["lateral_n"]),
                                             mu*w["load_n"]+1e-6)
        self.assertGreater(distances[1], distances[0])

    def test_curb_outside_center_ray(self):
        # 路緣在前輪中心 x=1.25 之外，但仍與輪形相交。
        curb = dict(entity_id="curb", position_m=[1.48, 0, .05],
                    shape=dict(kind="box", half_m=[.1, 2, .05]))
        with Physics() as sim:
            sim.configure(bodies=[chassis(4), road(), curb])
            first = car(sim.step())
            wheels = first["control"]["wheels"]
            self.assertEqual(wheels[0]["support_id"], "curb")
            self.assertLess(wheels[0]["normal"][0], 0)
            self.assertEqual(wheels[2]["support_id"], "road")
            self.assertGreater(wheels[0]["compression_m"], wheels[2]["compression_m"])
            last = car(sim.step(ticks=60))
            self.assertGreater(last["position_m"][0], 3)
            self.assertTrue(last["control"]["grounded"])

    def test_air_landing(self):
        with Physics() as sim:
            sim.configure(bodies=[chassis(0, 1.6), road()])
            first = car(sim.step(intents=controls(drive=1)))
            self.assertEqual(first["velocity_mps"][0], 0)
            for w in first["control"]["wheels"]:
                self.assertEqual(w["traction_n"], [0, 0, 0])
                self.assertGreater(w["omega_rad_s"], 0)
                self.assertFalse(w["grounded"])
            last = car(sim.step(ticks=119))
            self.assertTrue(last["control"]["grounded"])
            self.assertAlmostEqual(last["position_m"][2], .55, delta=.005)
            record("landing", list(map(car, sim.inspect(start_tick=1, end_tick=120)["frames"])))

    def test_dynamic_road_and_turn(self):
        with Physics() as sim:
            sim.configure(bodies=[chassis(10), road(mode="dynamic", mass_kg=2400)])
            world = sim.step(intents=controls(brake=1, steer=.75))
            b = car(world)
            other = next(o for o in world["bodies"] if o["entity_id"] == "road")
            self.assertGreater(other["velocity_mps"][0], 0)
            self.assertAlmostEqual(b["velocity_mps"][0]+2*other["velocity_mps"][0], 10)
            self.assertAlmostEqual(b["velocity_mps"][1]+2*other["velocity_mps"][1], 0)
            for w in b["control"]["wheels"]:
                self.assertLessEqual(math.hypot(w["longitudinal_n"], w["lateral_n"]),
                                     .8*w["load_n"]+1e-6)

    def test_drive_with_steering(self):
        with Physics() as sim:
            sim.configure(bodies=[chassis(0), road()])
            result = car(sim.step(ticks=60, intents=controls(60, drive=1, steer=.3)))
            self.assertGreater(result["position_m"][0], 1)
            self.assertGreater(result["position_m"][1], 0)
            self.assertGreater(result["yaw_rad"], 0)
