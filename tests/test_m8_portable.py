"""M8 可攜身份使用原始資料與編譯值，本機編輯仍必須固定來源修訂。"""
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from b3d import B3DError, cli, game, m8_gui, m8_store as assets, store
from b3d.m20 import world_data


class PortableAssets(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def call(self, ws, op, target, **params):
        req = dict(protocol="1.0", request_id=uuid4().hex, operation="game.asset." + op,
                   targets=[target], parameters=params,
                   options={} if op == "inspect" else dict(idempotency_key=uuid4().hex))
        cli.validate(req)
        return game.dispatch(ws, req)["items"][0]

    def source(self, name, height=1, authorized=True):
        ws = self.root / name
        store.init(ws, "demo")
        # One anonymous child plus an explicit authored ID. The glTF byte stream
        # is fixed even when only its external vertex buffer changes.
        doc = dict(asset={"version": "2.0"}, scene=0, scenes=[dict(nodes=[0])],
                   nodes=[dict(extras=dict(b3d_id="mast"), children=[1]), dict(name="sail", mesh=0)],
                   buffers=[dict(uri="vertices.bin", byteLength=36)],
                   bufferViews=[dict(buffer=0, byteLength=36)],
                   accessors=[dict(bufferView=0, componentType=5126, type="VEC3", count=3)],
                   meshes=[dict(primitives=[dict(attributes={"POSITION": 0})])])
        (ws / "boat.gltf").write_bytes(assets.encode(doc))
        (ws / "vertices.bin").write_bytes(pack("<9f", 0, 0, 0, 1, 0, 0, 0, height, 0))
        row = self.call(ws, "import", "boat", format="gltf", path="boat.gltf",
                        portable=True, authorized=authorized)
        return ws, dict(asset_id="boat", revision=row["revision"])

    def compile(self, ws, reference, **options):
        return self.call(ws, "compile", "sea", sources=[reference], release=True, portable=True, **options)

    def test_packages_are_equal_across_workspaces(self):
        copies = []
        for name in ("west", "東 岸"):
            ws, ref = self.source(name)
            row = self.compile(ws, ref, package_path="export")
            folder = game.data_root(ws, "main") / "assets"
            lock = assets.manifest(folder, row["manifest_digest"])
            self.assertEqual(lock["source_identity"], "b3d.portable/1")
            self.assertEqual(lock["sources"], row["portable_sources"])
            self.assertNotEqual(lock["sources"][0]["revision"], ref["revision"])
            info = self.call(ws, "inspect", "boat", revision=ref["revision"])
            self.assertEqual(info["references"], [dict(world_id="sea", manifest_digest=row["manifest_digest"])])
            self.assertEqual(info["params"]["workspace"], str(ws.resolve()))
            package = {p.relative_to(ws / "export").as_posix(): p.read_bytes()
                       for p in (ws / "export").rglob("*") if p.is_file()}
            for payload in package.values():
                self.assertNotIn(ref["revision"].encode(), payload)
                self.assertNotIn(ws.name.encode(), payload)
            copies.append((ref["revision"], row["portable_sources"], package, world_data(folder, ["sea"])))
        self.assertNotEqual(copies[0][0], copies[1][0])
        self.assertEqual(copies[0][1:], copies[1][1:])

    def test_dependency_transform_and_authorization(self):
        ws, ref = self.source("base")
        ws2, ref2 = self.source("taller", height=3)
        self.assertEqual(self.call(ws, "inspect", "boat")["source_digest"],
                         self.call(ws2, "inspect", "boat")["source_digest"])
        first = self.compile(ws, ref)
        changed = self.compile(ws2, ref2)
        self.assertNotEqual(first["portable_sources"], changed["portable_sources"])
        self.assertNotEqual(first["manifest_digest"], changed["manifest_digest"])
        matrix = [1, 0, 0, 2, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
        mount = self.compile(ws, dict(ref, transform=matrix), private=True)
        self.assertEqual(mount["portable_sources"], [dict(first["portable_sources"][0], transform=matrix)])
        self.assertNotEqual(first["manifest_digest"], mount["manifest_digest"])
        self.assertEqual(self.compile(ws, ref, estimate=True)["manifest_digest"], first["manifest_digest"])
        with self.assertRaises(B3DError) as error:
            self.compile(*self.source("unapproved", authorized=False))
        self.assertEqual(error.exception.code, "PERMISSION_DENIED")

    def test_local_pick_and_manual_override(self):
        ws, ref = self.source("author")
        root = game.data_root(ws, "main")
        folder = root / "assets"
        row = self.compile(ws, ref)
        data = (1).to_bytes(4, "little")
        (root / "id.bin").write_bytes(data)
        view = dict(instance_id="demo", width=1, height=1, module_lock={"manifest_digest": row["manifest_digest"]},
                    mapping=[dict(entity_id="mast", instance_id="demo", id=1)],
                    planes={"instance_id": dict(path="id.bin", digest=assets.digest(data))})

        def pick(rev):
            return m8_gui.pick(root, view, "demo", "boat", rev, 0, 0)

        self.assertEqual(pick(ref["revision"]), "mast")
        source = assets.read(folder, "boat", ref["revision"])
        replica = assets.publish(folder, "boat", source["asset"], source["path"],
                                 source["params"], ref["revision"])
        with self.assertRaises(ValueError):
            pick(replica["revision"])
        same = self.compile(ws, dict(ref, revision=replica["revision"]))
        self.assertEqual(same["manifest_digest"], row["manifest_digest"])
        self.assertEqual(pick(replica["revision"]), "mast")
        source["asset"]["nodes"]["mast"]["visible"] = False
        edit = assets.publish(folder, "boat", source["asset"], source["path"],
                              source["params"], replica["revision"])
        edited = self.compile(ws, dict(ref, revision=edit["revision"]))
        self.assertNotEqual(edited["portable_sources"], row["portable_sources"])
        with self.assertRaises(ValueError):
            pick(edit["revision"])

    def test_default_mode_remains_local(self):
        ws, ref = self.source("local")
        args = dict(sources=[ref], release=True)
        old = self.call(ws, "compile", "sea", **args)
        self.assertNotIn("portable_sources", old)
        self.compile(ws, ref)
        new = self.call(ws, "compile", "sea", **args, portable=False)
        self.assertEqual(old["manifest_digest"], new["manifest_digest"])
        manifest = assets.manifest(game.data_root(ws, "main") / "assets", new["manifest_digest"])
        self.assertEqual(manifest["sources"], [ref])
        self.assertNotIn("source_identity", manifest)
