"""只驗證候選清單與通道範圍，不啟動遊戲。"""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from b3d import B3DError, game, m20, store
from scripts.m20_candidate import call
from scripts.m20_compare import check_world_manifest, qa_targets


class WorldGroup(unittest.TestCase):
    def setUp(self):
        self.worlds = {"coast": dict(source="embedded", world_revision="1"*64)}
        self.files = {}
        for name in ("gate", "lamp"):
            sha = m20.digest((name + "-content").encode())
            self.worlds[name] = dict(source="game.asset.compile", world_revision=m20.digest(name),
                                     content_sha256=sha)
            self.files["worlds/" + m20.digest(name.encode()) + ".json"] = dict(sha256=sha)
        self.index = dict(targets=sorted(self.worlds), entry_world_id="coast", worlds=self.worlds)

    def test_group(self):
        self.assertEqual(qa_targets(self.index), ["coast", "gate", "lamp"])
        old = dict(self.index, targets=["coast"], worlds={"coast": self.worlds["coast"]})
        self.assertEqual(qa_targets(old), ["coast"])
        for bad in (dict(self.index, targets=["coast"]), dict(self.index, entry_world_id="lamp"),
                    dict(self.index, targets=["coast", "gate", "gate"]), dict(old, targets=["lamp"])):
            with self.assertRaises(ValueError):
                qa_targets(bad)
        for key, item in (("coast", dict(content_sha256="0"*64)), ("gate", dict(source="embedded")),
                          ("lamp", dict(content_sha256="!")), ("gate", dict(world_revision=""))):
            bad = deepcopy(self.index)
            bad["worlds"][key].update(item)
            with self.assertRaises(ValueError):
                qa_targets(bad)

    def test_content(self):
        for product in ("player", "editor", "server", "sdk"):
            files = self.files if product in ("player", "editor") else {}
            manifest = dict(self.index, product=product, asset_sources=list(files))
            check_world_manifest(self.index, manifest, files)
            for bad in (dict(manifest, worlds={}), dict(manifest, entry_world_id="gate"),
                        dict(manifest, asset_sources=list(files) + [next(iter(self.files))])):
                with self.assertRaises(ValueError):
                    check_world_manifest(self.index, bad, files)
            with self.assertRaises(ValueError):
                check_world_manifest(self.index, manifest, {} if files else self.files)
            swapped = dict(zip(self.files, reversed(list(self.files.values()))))
            with self.assertRaises(ValueError):
                check_world_manifest(self.index, manifest, swapped)

    def test_inspect_scope(self):
        with TemporaryDirectory() as temp:
            ws = Path(temp).resolve() / "workspace"
            store.init(ws, "release")
            release = dict(release_id=m20.digest(self.index))
            root = game.data_root(ws, "main") / "release" / release["release_id"]
            root.mkdir(parents=True)
            (root / "index.json").write_bytes(m20.encode(dict(self.index, **release)))
            state = call(ws, "inspect", release, targets=qa_targets(self.index))
            self.assertEqual(state["channels"], [])
            with self.assertRaises(B3DError) as error:
                call(ws, "inspect", release, targets=["coast"])
            self.assertEqual(error.exception.code, "INVALID_ARGUMENT")
