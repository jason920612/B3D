"""M20 editor lamp regression cases. No display or installed editor required."""
import copy
import struct
import unittest

from scripts import m20_editor_lamp as lamp


def renderer():
    return {"device": {"api": "1.3.270", "backend": "vulkan", "name": "test GPU",
                       "driver": "test", "device_type": 2, "available": True},
            "backend": "vulkan", "requested": "vulkan", "fallbacks": [], "frames": 1,
            "capture": {"backend": "vulkan", "frame": 1}}


class EditorLamp(unittest.TestCase):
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
