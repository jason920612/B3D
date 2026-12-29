"""M12 同一原生工作階段的層切換、常駐頁重用與新程序恢復。"""
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.m12_stream import Trial


HOST = Path(os.environ.get("B3D_M12_HOST", ""))


@unittest.skipUnless(HOST.is_file(), "set B3D_M12_HOST to b3d-game with world and b3d_counter_v1")
class ResidentLedger(unittest.TestCase):
    def test_layer_switch_and_restart(self):
        with TemporaryDirectory() as directory:
            trial = Trial(HOST, Path(directory))
            revision = trial.build(cells=["0,0"])
            instance = trial.create()
            records = []
            for tick, layer in enumerate(("collision", "collision", "visual", "visual"), 1):
                source = dict(source_id="view", cells=["0,0"], layers=[layer])
                records.append(dict(tick=tick, revision=revision, prediction_ms=0,
                                    input=dict(tick=tick, sources=[source]),
                                    activated=["0,0"] if tick == 1 else [], unloaded=[], events=[]))
            result = trial.call("world.stream", instance, replay=records)
            self.assertTrue(result["committed"])
            self.assertEqual([row["reads"] for row in result["samples"]], [1, 0, 0, 0])
            self.assertEqual(result["ready"], {"0,0": ["visual"]})
            before = trial.call("world.inspect", instance, residency=True)
            self.assertEqual(before["ready"], result["ready"])
            self.assertEqual(before["since"], {"0,0": 1})
            self.assertGreater(before["page_bytes"]["0,0"], 0)
            # 本機宿主的閒置期限為五秒，確認新宿主必須重讀常駐頁。
            time.sleep(6)
            restarted = trial.stream(instance, 5, records[0]["input"]["sources"][0])
            self.assertTrue(restarted["committed"])
            self.assertEqual(restarted["reads"], 1)
            self.assertEqual(restarted["activated"], [])
            after = trial.call("world.inspect", instance, residency=True)
            self.assertEqual(after["ready"], {"0,0": ["collision"]})
            for key in ("active", "since", "page_bytes"):
                self.assertEqual(before[key], after[key])
