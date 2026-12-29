"""M3 可攜快照。真實 Blender 重開另由 B3D_TEST_BLENDER 控制。"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from b3d import B3DError, bundle, store


class StudioBundleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.src = self.root / "原工作區"
        self.pack = self.root / "package"
        self.dst = self.root / "新 工作區"
        store.init(self.src, "M3")

    def export(self):
        return bundle.dispatch(self.src, {"operation": "workspace.export",
                                          "parameters": {"path": str(self.pack)}})

    def restore(self):
        return bundle.dispatch(self.dst, {"operation": "workspace.import",
                                          "parameters": {"path": str(self.pack)}})

    def scene(self, content=b"blend"):
        from b3d import studio
        relative = Path(".b3d", "studio", uuid4().hex)
        directory = self.src / relative
        (directory / "frames").mkdir(parents=True)
        (directory / "scene.blend").write_bytes(content)
        (directory / "frames" / "0001.png").write_bytes(b"frame")
        (directory / "frames" / "0002.png").write_bytes(b"frame2")
        (directory / "frames" / "personal.txt").write_bytes(b"not an artifact")
        result = {"path": "studio://frames/0001.png",
                  "files": ["studio://frames/0001.png", "studio://frames\\0002.png"]}
        with closing(store.connect(self.src)) as db, store.transaction(db):
            studio.ensure(db)
            revision = store.advance(db, actor="A", operation="scene.create")
            db.execute("""INSERT INTO studio_versions(scene_id,revision,directory,payload,sha256)
                          VALUES (?,?,?,?,?)""", ("Studio", revision, relative.as_posix(),
                                                  json.dumps({"results": [result]}),
                                                  hashlib.sha256(content).hexdigest()))
        return relative

    def test_studio_history_and_outputs(self):
        old, new = self.scene(), self.scene(b"new")
        (self.src / ".b3d/studio/unfinished").mkdir()
        (self.src / ".b3d/studio/unfinished/scene.blend").write_bytes(b"staged")
        info = self.export()
        self.assertEqual(info["scenes"], ["Studio"])
        self.assertEqual(self.restore()["revision"], info["revision"])
        with closing(store.connect(self.dst)) as db:
            rows = db.execute("SELECT directory FROM studio_versions ORDER BY rowid")
            self.assertEqual([Path(row[0]) for row in rows], [old, new])
        self.assertEqual((self.dst / old / "scene.blend").read_bytes(), b"blend")
        self.assertEqual((self.dst / new / "scene.blend").read_bytes(), b"new")
        self.assertEqual((self.dst / new / "frames/0001.png").read_bytes(), b"frame")
        self.assertEqual((self.dst / new / "frames/0002.png").read_bytes(), b"frame2")
        self.assertFalse((self.pack / new.relative_to(".b3d") / "frames/personal.txt").exists())
        self.assertFalse((self.dst / ".b3d/studio/unfinished").exists())

    def test_missing_scene_or_changed_output_aborts_import(self):
        relative = self.scene().relative_to(".b3d")
        self.export()
        (self.pack / relative / "frames/0001.png").write_bytes(b"other")
        with self.assertRaises(B3DError):
            self.restore()
        self.assertFalse(self.dst.exists())
        (self.pack / relative / "scene.blend").unlink()
        with self.assertRaises(B3DError) as ctx:
            self.restore()
        self.assertEqual(ctx.exception.code, "MISSING_DEPENDENCY")
        self.assertFalse(self.dst.exists())

    def test_disallowed_studio_path_not_exported(self):
        self.scene()
        with closing(store.connect(self.src)) as db:
            db.execute("UPDATE studio_versions SET directory='.b3d/studio/../../other'")
        with self.assertRaises(B3DError):
            self.export()
        self.assertFalse(self.pack.exists())

    def test_tool_and_simulation(self):
        from b3d import tool_registry, sim, tools
        examples = Path(__file__).resolve().parents[1] / "examples"
        manifest = json.loads((examples / "tools/road/manifest.json").read_bytes())
        spec = tool_registry.register(self.src, manifest)["spec"]
        lock = tool_registry.install(self.src, spec)["lock"]
        run = sim.dispatch(self.src, {"operation": "sim.run", "parameters": {
            "file": str(examples / "simulation/bounce.json"), "workers": 1}})
        road = tools.dispatch(self.src, {"operation": "tool.run", "targets": [spec],
                                         "parameters": {"input": manifest["examples"][0]}})
        info = self.export()
        self.assertEqual([info[k] for k in ("tool_packages", "tool_runs", "sim_runs")], [1, 1, 1])
        self.restore()
        self.assertEqual(tool_registry.resolve(self.dst, spec)["lock"], lock)
        saved = sim.dispatch(self.dst, {"operation": "sim.inspect",
                                        "parameters": {"run_id": run["run_id"]}})
        self.assertEqual(saved["digest"], run["digest"])
        replay = tools.dispatch(self.dst, {"operation": "tool.replay", "targets": [road["run_id"]],
                                           "parameters": {}})
        self.assertEqual(replay["mesh_digest"], road["mesh_digest"])

    def test_import_rejects_a_stale_active_tool_lock(self):
        from b3d import tool_registry
        file = Path(__file__).resolve().parents[1] / "examples/tools/road/manifest.json"
        spec = tool_registry.register(self.src, json.loads(file.read_bytes()))["spec"]
        tool_registry.install(self.src, spec)
        with closing(store.connect(self.src)) as db:
            db.execute("UPDATE tool_active SET lock_json='{}'")
        self.export()
        with self.assertRaises(B3DError) as ctx:
            self.restore()
        self.assertEqual(ctx.exception.code, "REVISION_CONFLICT")
        self.assertFalse(self.dst.exists())

    @unittest.skipUnless(os.getenv("B3D_TEST_BLENDER") == "1", "請指定 B3D_TEST_BLENDER=1")
    def test_real_blend_move_reopen(self):
        from b3d import studio
        initial = studio.create(self.src, "Studio", steps=[
            {"operation": "mesh.cube", "parameters": {"name": "Base", "size": 1}},
            {"operation": "export.scene", "parameters": {"format": "obj"}}])
        files = {Path(p).name: Path(p).read_bytes() for p in initial["results"][-1]["files"]}
        self.assertIn("model.obj", files)
        self.export()
        self.src.rename(self.root / "moved")
        self.restore()
        restored = studio.inspect(self.dst, initial["scene_id"])
        outputs = [Path(p) for p in restored["results"][-1]["files"]]
        self.assertTrue(all(p.is_relative_to(self.dst) for p in outputs))
        self.assertEqual({p.name: p.read_bytes() for p in outputs}, files)
        edited = studio.apply(self.dst, initial["scene_id"], [
            {"operation": "mesh.cube", "parameters": {"name": "Block", "size": 2}}])
        self.assertEqual({obj["name"] for obj in edited["objects"]}, {"Base", "Block"})
        self.assertTrue(Path(edited["artifacts"]["blend"]).is_relative_to(self.dst))
