"""M20 editor lamp regression cases. No display or installed editor required."""
import copy
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from scripts import m20_editor_lamp as lamp


def renderer():
    return {"device": {"api": "1.3.270", "backend": "vulkan", "name": "test GPU",
                       "driver": "test", "device_type": 2, "available": True},
            "backend": "vulkan", "requested": "vulkan", "fallbacks": [], "frames": 1,
            "capture": {"backend": "vulkan", "frame": 1}}


class EditorLamp(unittest.TestCase):
    def test_replay_requires_recorded_prefix_and_digest(self):
        scene = b'{"nodes": {}}'
        content = lamp.digest(scene)
        header = dict(format="island.trace.1", initial=dict(mode="windowed", tick=0,
                      content=json.loads(scene), manifest_digest=content))
        first, last = dict(tick=1, digest="one"), dict(tick=2, digest="two")
        recorded = dict(last, replayed=False, content_sha256=content)
        output = dict(first, replayed=True)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            lines = [(json.dumps(value)+"\n").encode() for value in (header, first, last)]
            (root/"test.trace.jsonl").write_bytes(b"".join(lines))
            (root/"test.record.json").write_text(json.dumps(recorded))
            prefix = root/"test.first.jsonl"
            prefix.write_bytes(b"".join(lines[:2]))
            proof = lamp.replay_proof(root, "test", scene, output)
            self.assertEqual(proof["recorded_ticks"], 2)
            with self.assertRaises(ValueError):
                lamp.replay_proof(root, "test", scene, dict(output, digest="two"))
            prefix.write_bytes(lines[0]+lines[2])
            with self.assertRaises(ValueError):
                lamp.replay_proof(root, "test", scene, output)

    def test_adapter_classification(self):
        r = renderer()
        self.assertTrue(lamp.device_info(r, "vulkan")["hardware"])
        for change in (dict(device_type=4), dict(device_type=0), dict(software=True),
                       dict(name="llvmpipe"), dict(name="unknown"), dict(name="Microsoft Basic Render Driver")):
            run = copy.deepcopy(r)
            run["device"].update(change)
            self.assertFalse(lamp.device_info(run, "vulkan")["hardware"])

    def test_missing_driver_old_vulkan_and_fallback(self):
        r = renderer()
        for field, value in (("api", "1.2.299"), ("driver", ""), ("available", False)):
            run = copy.deepcopy(r)
            run["device"][field] = value
            with self.assertRaises(ValueError):
                lamp.device_info(run, "vulkan")
        r["fallbacks"] = ["d3d12"]
        with self.assertRaises(ValueError):
            lamp.device_info(r, "vulkan")

    def test_sample_is_ground_only(self):
        frame = bytearray(54 + 960*540*4)
        frame[:2] = b"BM"
        struct.pack_into("<I", frame, 10, 54)
        struct.pack_into("<iiHHI", frame, 18, 960, -540, 1, 32, 0)
        for x in (174,786):
            frame[54+(470*960+x)*4] = 127
        for label in lamp.LABELS:
            self.assertEqual(lamp.pixels(frame,label),[bytes(3)]*2400)
        with self.assertRaises(ValueError):
            lamp.pixels(frame[:-1],"before")
