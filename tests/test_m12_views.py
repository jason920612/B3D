"""M12-A05 核對器的反例，未使用實體顯示裝置。"""
import copy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.check_m12_views import cells, deficit_check, frame_data, ppm, sha, stats


class RouteChecks(unittest.TestCase):
    def setUp(self):
        # 第 5 步，副視圖 x=-2048 正好換格。前一幀兩視圖仍在同格。
        self.old = cells([-9], 4)
        active = cells([-9, -8], 4)
        self.near = cells([-9, -8], 2)
        self.row = dict(frame=5, tick=5, elapsed_ns=100, commit_ns=3, step_ns=5,
                        render_ns=10, active=list(active), required=list(self.near),
                        required_reads=[], reads=9, unloaded=[], missing=[], fallback_lod=[],
                        ram_private=1, ram_peak=2, ram_staging=1, vram_resident=1, vram_usage=1,
                        views=[dict(x=-2198, origin=-9, hash="a"*64, covered=1, vertices=75),
                               dict(x=-2048, origin=-8, hash="b"*64, covered=1, vertices=75)],
                        cell_vertices=dict.fromkeys(active, 3))

    def test_change_of_origin(self):
        active, origins, elapsed = frame_data(self.row, 5, self.old, 80)
        self.assertEqual((len(active), origins, elapsed), (90, [-9, -8], 100))
        self.assertEqual((len(self.old), len(self.near)), (81, 30))
        for key, replacement in [("tick", 4), ("required", list(cells([-9], 2))),
                                 ("active", list(self.old)), ("reads", 0),
                                 ("required_reads", ["-8,0"]), ("unloaded", ["-9,0"]),
                                 ("cell_vertices", {}), ("elapsed_ns", 79)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                frame_data(dict(self.row, **{key: replacement}), 5, self.old, 80)
        for key, replacement in [("hash", "a"*64), ("vertices", 0), ("origin", -9),
                                 ("covered", 0), ("x", -2048.01)]:
            row = copy.deepcopy(self.row)
            row["views"][1][key] = replacement
            with self.subTest(key=key), self.assertRaises(ValueError):
                frame_data(row, 5, self.old, 80)

    def test_refusal_at_one_byte(self):
        active = set(self.row["active"])
        refusal = dict(committed=False, tick=5, requested_tick=6, retry_tick=6,
                       active=list(active), missing=list(self.near), reads=0,
                       deficit={"ram_bytes": 99}, estimated={"ram_bytes": 100},
                       failures={c: {"reason": "RESOURCE_EXHAUSTED"} for c in self.near})
        self.assertEqual(deficit_check(refusal, 5, active, self.near), {"ram_bytes": 99})
        for key, bad in [("committed", True), ("tick", 6), ("retry_tick", 5),
                         ("active", []), ("reads", 1), ("deficit", {"ram_bytes": 1})]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                deficit_check(dict(refusal, **{key: bad}), 5, active, self.near)

    def test_percentiles_and_last_sample(self):
        samples = [2_000_000]*6840 + [2_000_001]*360
        stats1 = stats(samples, 2_000_000)
        self.assertEqual(stats1["p95"], 2_000_000)
        self.assertEqual((stats1["over"], stats1["longest_consecutive"]), (360, 360))
        samples[0] += 1
        self.assertEqual(stats(samples, 2_000_000)["p95"], 2_000_001)

    def test_pixel_evidence(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"view-0-1.ppm"
            frame = bytearray(1920*1080*3)
            frame[3*(4*1920+4)] = 77
            path.write_bytes(b"P6\n1920 1080\n255\n"+frame)
            sampled = bytearray(480*270*3)
            sampled[3*(480+1)] = 77
            view = dict(hash=sha(sampled), covered=1)
            self.assertEqual(ppm(path, view), sha(path.read_bytes()))
            with self.assertRaises(ValueError):
                ppm(path, dict(view, covered=0))
            frame[3*(4*1920+4)] = 78
            path.write_bytes(b"P6\n1920 1080\n255\n"+frame)
            with self.assertRaises(ValueError):
                ppm(path, view)
