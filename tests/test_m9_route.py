"""M09-A07 控制器測試場。遊戲座位切換與任務由 M10 另驗。"""
import unittest

from tests.test_m9 import Physics


def box(name, center, half, **options):
    return dict(entity_id=name, position_m=center, shape=dict(kind="box", half_m=half), **options)


def course():
    return [
        dict(entity_id="player", position_m=[0, 0, 1.5], controller="character"),
        box("tower", [0, 0, .1], [1, 1, .5]),
        box("step2", [1.5, 0, -.1], [.5, 1, .5]),
        box("step1", [2.5, 0, -.3], [.5, 1, .5]),
        box("dock", [3.5, 0, -.5], [.5, 1, .5]),
        box("ferry", [5.25, 0, -.5], [1.25, 1, .5], mode="kinematic", velocity_mps=[.5, 0, 0]),
        box("road", [108, 0, -.5], [100, 6, .5]),
        box("crate", [12, 0, .5], [.5]*3, mode="dynamic", mass_kg=5),
        box("plate", [13, 0, .05], [.15, .75, .05], response="sensor", layer=2, mask=1),
        dict(entity_id="car", position_m=[15, 3, .55], controller="vehicle"),
    ]


class RouteTests(unittest.TestCase):
    def test_route(self):
        with Physics() as sim:
            sim.configure(bodies=course(), targets=["island", "twin"])
            walk = dict(kind="character", entity_id="player", move=[1, 0])
            drive = dict(kind="vehicle", entity_id="car")
            # 以固定輸入推進，讀取不同頻率的快照不回寫控制狀態。
            stages = [(83, walk), (1, dict(walk, jump=True)), (130, walk),
                      (180, dict(drive, drive=1)), (240, dict(drive, brake=1))]
            targets = ["island", "twin"]
            for seq, (ticks, intent) in enumerate(stages, 1):
                inputs = [dict(intent, source="pilot", sequence=seq, duration_ticks=ticks)]
                a, b = sim.step(ticks=ticks, targets=targets, intents=inputs, trace=True)
                self.assertEqual(a["trace"], b["trace"])
                if seq == 1:
                    self.assertEqual(a["bodies"][0]["control"]["support_id"], "ferry")
                elif seq == 2:
                    self.assertTrue(a["bodies"][0]["control"]["jumped"])
                    sim.configure(restore_from="twin", tick=84, targets=["restored"])
                    targets[1] = "restored"
                elif seq == 3:
                    self.assertEqual(a["bodies"][0]["control"]["support_id"], "road")
                    self.assertGreater(a["bodies"][7]["position_m"][0], 12.5)
                    frames = sim.inspect(start_tick=1, end_tick=214, fields=["events"])["frames"]
                    self.assertTrue(any(e["kind"] == "trigger.enter" and "crate" in e["pair"]
                                        for frame in frames for e in frame["events"]))
                elif seq == 4:
                    self.assertGreater(a["bodies"][-1]["velocity_mps"][0], 1)
                else:
                    self.assertLess(abs(a["bodies"][-1]["velocity_mps"][0]), .1)
                    self.assertGreater(a["bodies"][-1]["position_m"][0], 20)
