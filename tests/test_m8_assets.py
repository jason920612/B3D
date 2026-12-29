"""M08-A04。只拷貝發布清單和已引用的資料塊至乾淨執行目錄。"""
import base64
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from b3d import B3DError, cli, game, store
from b3d import m8_store as assets
from b3d.m8_assets import reapply_generated
from b3d.m8_compile import compile_assets
from b3d.m8_exchange import export_asset
from test_m8_exchange import ruler

ROOT = Path(__file__).resolve().parents[1]
EXE = Path(os.environ.get("B3D_M8_GAME",ROOT/".runtime/game/build/b3d-game.exe"))


class Assets(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        store.init(self.root,"author")
        self.folder = game.data_root(self.root,"main")/"assets"
        export_asset(ruler(),self.root/"test.gltf",{})
        self.source = self.call("import",format="gltf",path="test.gltf")
        self.refs = [dict(asset_id="ruler",revision=self.source["revision"])]

    def call(self,verb,target="ruler",base=None,**params):
        request = dict(protocol="1.0",request_id=uuid4().hex,operation="game.asset."+verb,
                       targets=[target],parameters=params)
        if base:
            request["base_revision"] = base
        if verb!="inspect":
            request["options"] = dict(idempotency_key=uuid4().hex)
        cli.validate(request)
        return game.dispatch(self.root,request)["items"][0]

    def test_compile_twice_and_preserve(self):
        first = self.call("compile","island",sources=self.refs,quality="base")
        self.assertTrue(first["published"])
        # 第二次使用同一固定輸入，完全空的資料塊和快取目錄。
        fresh = self.root/"fresh"
        shutil.copytree(self.folder/"versions",fresh/"versions")
        other = compile_assets(fresh,"island",dict(sources=self.refs,quality="base"))
        self.assertEqual(first["manifest_digest"],other["manifest_digest"])
        self.assertEqual([b["digest"] for b in first["blocks"]],[b["digest"] for b in other["blocks"]])
        current = self.folder/"worlds"/assets.digest(b"island")
        before = current.read_bytes()
        self.assertEqual(self.call("inspect")["references"][0]["manifest_digest"],before.decode())
        self.assertFalse(self.call("compile","island",sources=self.refs,estimate=True,quality="base")["published"])
        with self.assertRaises(B3DError) as err:
            self.call("compile","island",sources=self.refs,quality="base",storage_bytes=1)
        self.assertEqual(err.exception.code,"RESOURCE_EXHAUSTED")
        with self.assertRaises(B3DError) as err:
            compile_assets(self.folder,"island",dict(sources=self.refs,quality="base"),lambda:True)
        self.assertEqual(err.exception.code,"CANCELLED")
        staged = self.call("compile","island",sources=self.refs,quality="base",private=True,
                           proxies=[dict(entity_id="A",shape="box")])
        block = self.folder/"blocks"/next(b["digest"] for b in staged["blocks"] if b["kind"]=="proxies")
        block.write_bytes(b"damaged")
        with self.assertRaises(B3DError) as err:
            self.call("compile","island",sources=self.refs,quality="base",proxies=[dict(entity_id="A",shape="box")])
        self.assertEqual(err.exception.code,"INTEGRITY_ERROR")
        self.assertEqual(current.read_bytes(),before)
        for item in first["blocks"]:
            assets.load(self.folder/"blocks"/item["digest"],item["digest"])

    def test_texture_only(self):
        from PIL import Image
        first = self.call("compile","world",sources=self.refs)
        buf = BytesIO()
        Image.new("RGBA",(4,4),(80,20,30,255)).save(buf,"PNG")
        other = ruler()
        other["textures"]["pixel"]["data"] = base64.b64encode(buf.getvalue()).decode()
        export_asset(other,self.root/"another.gltf",{})
        updated = self.call("import",base=self.source["revision"],format="gltf",path="another.gltf")
        second = self.call("compile","world",sources=[dict(asset_id="ruler",revision=updated["revision"])],
                           proxies=[dict(entity_id="A",shape="box")],private=True)
        self.assertFalse(second["published"])
        self.assertEqual((self.folder/"worlds"/assets.digest(b"world")).read_text(),first["manifest_digest"])
        self.assertEqual([b["reason"] for b in second["blocks"] if b["kind"]=="meshes"],["verified_hit"])
        self.assertEqual([b["reason"] for b in second["blocks"] if b["kind"]=="textures"],["new_input"])
        self.assertEqual(self.call("inspect")["source_map"]["A"]["fields"]["base_color"]["write"],"instance")
        self.call("export",revision=self.source["revision"],format="glb",path="copy.glb")
        self.assertTrue((self.root/"copy.glb").exists())

    def test_rebuild_preserves_generated_override(self):
        model = ruler()
        model["nodes"]["A"]["source"] = dict(generated=True,b3d_source="city/west/homes/lot-01")
        override = [dict(entity_id="A",field="base_color",value=[0,0,1,1])]
        copy,_ = reapply_generated("city",model,override,None,{"format":"glb"},None)
        self.assertEqual(copy["materials"][copy["nodes"]["A"]["materials"][0]]["base_color"],[0,0,1,1])
        self.assertEqual(copy["nodes"]["B"]["materials"],["paint"])
        self.assertEqual(model["nodes"]["A"]["materials"],["paint"])
        self.assertEqual(model["materials"],ruler()["materials"])
        del model["nodes"]["A"]
        with self.assertRaises(B3DError) as err:
            reapply_generated("city",model,override,None,{"format":"glb"},None)
        self.assertEqual(err.exception.code,"REVISION_CONFLICT")
        self.assertEqual(err.exception.details["pending"],override)

    @unittest.skipUnless(os.environ.get("B3D_TEST_BLENDER")=="1","需可用的 Blender")
    def test_pinned_studio(self):
        from b3d import studio
        scene = studio.create(self.root,"Studio",provenance=dict(tool="locked-tool"))
        source = self.call("import","studio",format="blend",studio_scene="Studio",studio_revision=scene["revision"])
        self.assertEqual(source["metadata"]["source_sha256"],scene["sha256"])
        info = self.call("inspect","studio")
        self.assertEqual(info["params"]["studio_source"]["provenance"],dict(tool="locked-tool"))
        self.assertEqual(info["params"]["build_id"],scene["source"]["engine"]["build_id"])

    @unittest.skipUnless(EXE.is_file(),"需建置含 assets 模組的 b3d-game.exe")
    def test_portable_binary(self):
        new = self.call("import",base=self.source["revision"],format="gltf",path="test.gltf",authorized=True)
        report = self.call("compile","island",sources=[dict(asset_id="ruler",revision=new["revision"])],
                           quality="base",release=True,package_path="runtime")
        standalone = self.root/"runtime"
        binary = standalone/"b3d-game.exe"
        shutil.copyfile(EXE,binary)
        def remove_after_host_exit():
            deadline = time.monotonic()+30
            while True:
                try:
                    binary.unlink()
                    return
                except PermissionError:
                    if time.monotonic()>deadline:
                        raise
                    time.sleep(.2)
        self.addCleanup(remove_after_host_exit)
        for file in (standalone/"assets").glob("*/*"):
            self.assertNotIn(str(self.root).encode(),file.read_bytes())
        message = dict(protocol="1.0",request_id="check",workspace="offline",branch="main",
                       operation="game.asset.verify",targets=["island"],
                       parameters=dict(manifest_digest=report["manifest_digest"]))
        def run():
            reply = subprocess.run([binary,"--root",standalone],cwd=standalone,capture_output=True,
                                   input=(json.dumps(message)+"\n").encode(),timeout=45,
                                   env={**os.environ,"PATH":os.environ["SystemRoot"]+"\\System32"})
            return json.loads(reply.stdout)
        ok = run()
        self.assertTrue(ok["success"],ok)
        self.assertEqual(ok["result"]["items"][0]["nodes"],3)
        (standalone/"assets"/"blocks"/report["blocks"][0]["digest"]).write_bytes(b"bad")
        self.assertEqual(run()["error"]["code"],"INTEGRITY_ERROR")
