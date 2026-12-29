"""M20 must accept identical Windows component names on both host platforms."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from b3d import B3DError, m20_archive, m20_transfer
from scripts import m19_authoring


class PortableNames(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def reject(self, part):
        name = f"content/{part}/world.bin"
        with self.assertRaises(ValueError):
            m20_archive._validate_name(name)
        with self.assertRaises(ValueError):
            m19_authoring.validate(name, set())
        with self.assertRaises(B3DError) as denied:
            m20_transfer._local(self.root / name)
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")

    def test_reserved_component(self):
        devices = ["con", "Nul", "aux", "pRn", "conin$", "CONOUT$"]
        devices.extend(port + digit for port in ("cOm", "LPT") for digit in "123456789¹²³")
        for device in devices:
            for suffix in ("", ".dat", "  .map.json"):
                with self.subTest(device=device, suffix=suffix):
                    self.reject(device + suffix)

    def test_invalid_characters_and_endings(self):
        for part in ("world.", "world ", "stream:name", "a?b", "a|b", "a*b", "a\x1fb"):
            with self.subTest(part=part):
                self.reject(part)
        for name in ("../file", "a//b", "./file", "/file", "a\\b", "a/"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    m20_archive._validate_name(name)
                with self.assertRaises(ValueError):
                    m19_authoring.validate(name, set())

    def test_ordinary_names(self):
        for part in ("console", "com0", "COM10.zip", "lpt0", "LPT11", "COM⁴", "auxiliary",
                     "CONOUT", ".con", "world.aux", "世界 1"):
            with self.subTest(part=part):
                name = "assets/" + part
                m20_archive._validate_name(name)
                m19_authoring.validate(name, set())
                self.assertEqual(m20_transfer._local(self.root / name), self.root / name)
