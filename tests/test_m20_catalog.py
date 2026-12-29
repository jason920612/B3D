"""Synthetic manifests for catalog preflight. No fixture program may run."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b3d import m20
from scripts import m20_catalog as catalog


class TestCatalog(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.index = self.root / "index.json"
        index = dict(plan_id="1"*64, external_distribution=False, packages=[])
        for product, platform in m20.MATRIX:
            suffix = ".zip" if platform == "windows-x64" else ".tar.gz"
            row = dict(platform=platform, product=product, build_id="2"*64, external_distribution=False)
            manifest = dict(row, manifest_version=1, plan_id=index["plan_id"], files=[])
            if platform == catalog.PLATFORM:
                folder = self.root / product
                names = ["b3d-" + product + catalog.EXT]
                if product == "player":
                    names.append("b3d-client" + catalog.EXT)
                if product == "editor":
                    names += ["python/python.exe", "b3d/__init__.py", "b3d/__main__.py", "game/editor/launcher.py"]
                for name in names:
                    path = folder / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    raw = name.encode()
                    path.write_bytes(raw)
                    manifest["files"].append(dict(path=name, size=len(raw), sha256=sha256(raw).hexdigest()))
                (folder / "manifest.json").write_bytes(m20.encode(manifest))
            row.update(filename=f"b3d-{product}-{platform}{suffix}", manifest_digest=m20.digest(manifest))
            index["packages"].append(row)
        index["release_id"] = m20.digest(index)
        self.index.write_bytes(m20.encode(index))
        self.pin = sha256(self.index.read_bytes()).hexdigest()
        queries = patch.object(catalog, "discover", return_value={"response": {}})
        self.discover = queries.start()
        self.addCleanup(queries.stop)

    def read(self, roles=None, operation=None):
        return catalog.catalog(self.root, self.index, self.pin, roles, operation)

    def test_late_mismatch_prevents_all_launches(self):
        path = self.root / "sdk" / ("b3d-sdk" + catalog.EXT)
        path.write_bytes(b"x" * path.stat().st_size)
        with self.assertRaisesRegex(ValueError, "file_mismatch"):
            self.read(["player", "sdk"])
        self.discover.assert_not_called()

    def test_wrong_pin_and_changed_manifest(self):
        with self.assertRaisesRegex(ValueError, "digest_mismatch"):
            catalog.catalog(self.root, self.index, "0"*64)
        (self.root / "server/manifest.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "digest_mismatch"):
            self.read()
        self.discover.assert_not_called()

    def test_reject_extra_import_and_missing_client(self):
        (self.root / "editor/b3d/extra.py").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "unexpected_file"):
            self.read(operation="game.asset.compile")
        (self.root / "player" / ("b3d-client" + catalog.EXT)).unlink()
        with self.assertRaisesRegex(ValueError, "incomplete_product"):
            self.read(["player"])
        self.discover.assert_not_called()

    def test_filter_client_uses_only_player(self):
        (self.root / "editor/b3d/extra.py").write_bytes(b"")
        data = self.read(["client", "client"])
        self.assertEqual(list(data["products"]), ["player"])
        self.assertEqual(list(data["roles"]), ["client"])
        self.assertEqual(self.discover.call_count, 2)
        self.discover.assert_called_with(self.root / "player", ["./b3d-client" + catalog.EXT, "--schema"])
        self.assertFalse(data["operations_exercised"])

    def test_scoped_schema(self):
        for value in ["--help", "game.asset.compile --json", "game..asset", ""]:
            with self.assertRaisesRegex(ValueError, "invalid_operation"):
                self.read(operation=value)
        data = self.read(operation="game.asset.compile")
        self.assertEqual(list(data["roles"]), ["authoring"])
        self.assertEqual(self.discover.call_count, 1)
        self.assertEqual(self.discover.call_args.args[1][-3:], ["schema", "game.asset.compile", "--json"])
