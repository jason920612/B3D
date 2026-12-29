"""原始範例與包內地圖核對，無須啟動遊戲。"""
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from scripts import m20_editor_map as island


class EditorMap(unittest.TestCase):
    def test_count_rgb_pixels_not_channels_or_alpha(self):
        before = bytearray(54 + 960*540*4)
        before[:2] = b"BM"
        struct.pack_into("<I", before, 10, 54)
        struct.pack_into("<iiHHI", before, 18, 960, -540, 1, 32, 0)
        after = before.copy()
        after[57] = 255
        after[-4:] = bytes([1, 2, 3, 255])
        self.assertEqual(island.compare_bmp(before, after), 1)
        with self.assertRaises(ValueError):
            island.compare_bmp(before, after[:-1])

    def test_stale_recipe_is_rejected_even_in_a_new_snapshot(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            files = {}

            def put(name, data):
                path = root/"source"/name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes(data)
                files[name] = island.digest(data)

            def snapshot():
                data = json.dumps(files).encode()
                (root/"snapshot.json").write_bytes(data)
                return island.digest(data)

            for name in island.EXAMPLES:
                put("examples/"+name, b"{}\r\n")
            put(island.MODEL, b"{}")
            metadata = dict(format="island.relight.v1", tick_hz=60,
                            source_sha256=dict.fromkeys(island.EXAMPLES, island.digest(b"{}\n")))
            payload = json.dumps(dict(metadata=metadata))
            pin = island.digest(payload.encode())
            put(island.HEADER, (f'R"B3D({payload})B3D",\r\n'
                                f'inline constexpr char digest[] = "{pin}";').encode())
            result, _ = island.map_metadata(root, snapshot())
            self.assertEqual(result["content_sha256"], pin)
            put("examples/start/island.json", b"[]\n")
            with self.assertRaisesRegex(ValueError, "embedded_source_mismatch"):
                island.map_metadata(root, snapshot())
