"""只在暫存工作空間以文字封裝演練通道，不啟動遊戲或讀取實際候選。"""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b3d import game, m20, m20_archive, store
from scripts.m20_candidate import call, channels
from scripts.m20_channel_pair import BASELINE_PINS, check_history, check_pair, trusted_baseline


def package(root, version, assets):
    worlds = {"coast": dict(source="embedded", world_revision="1"*64)}
    files = {}
    for world in ("gate", "lamp"):
        payload = (world + assets).encode()
        files["worlds/" + m20.digest(world.encode()) + ".json"] = payload
        worlds[world] = dict(source="game.asset.compile", world_revision=m20.digest([assets, world]),
                             content_sha256=m20.digest(payload))
    index = dict(worlds=worlds, targets=sorted(worlds), entry_world_id="coast",
                 plan_id=m20.digest(version), external_distribution=False, packages=[])
    for product, platform in m20.MATRIX:
        name = product + "-" + platform + (".zip" if platform.startswith("windows") else ".tar.gz")
        stage = root.parent / "stage" / version / name
        stage.mkdir(parents=True)
        (stage / "sample.txt").write_text(version)
        content = files if product in ("player", "editor") else {}
        for path, raw in content.items():
            (stage / path).parent.mkdir(exist_ok=True)
            (stage / path).write_bytes(raw)
        meta = dict(plan_id=index["plan_id"], worlds=worlds, entry_world_id="coast", asset_sources=list(content))
        row = m20_archive.pack(stage, root / name, product, platform, meta)
        index["packages"].append(dict(row, filename=name))
    index["release_id"] = m20.digest(index)
    (root / "index.json").write_bytes(m20.encode(index))
    return index


class ChannelPair(unittest.TestCase):
    def test_adjacent_switch(self):
        self.exercise("causeway")

    def test_same_portable_assets(self):
        self.exercise("estuary")

    def exercise(self, baseline):
        stable = baseline == "estuary"
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ws = root / "workspace"
            store.init(ws, "兩版三世界")
            previous = package(root / "prior", "prior", "prior")
            current = package(root / "new", "new", "prior" if stable else "new")
            old = root / "prior/index.json"
            lock = dict(release_id=previous["release_id"], external_distribution=False,
                        evidence_sha256={"packages/index.json":m20.digest(previous)})
            path = root / f"M20_{baseline.upper()}_INTEGRATION.json"
            path.write_bytes(m20.encode(lock))
            self.enterContext(patch("scripts.m20_channel_pair.REPORT_DIR", root))
            self.enterContext(patch.dict(BASELINE_PINS, {baseline: (m20.digest(previous), m20.digest(lock))}))
            rid = current["release_id"]
            folder = game.data_root(ws, "main") / "release" / rid
            folder.parent.mkdir(parents=True)
            (root / "new").rename(folder)
            call(ws, "verify", dict(release_id=rid), targets=current["targets"])
            first = dict(release_id=rid, index_path=folder / "index.json")
            report = channels(ws, {}, first, targets=current["targets"], previous_index=old)
            delta = dict(current=rid, previous=previous["release_id"], packages={})
            for p in current["packages"]:
                changes = []
                if not stable and p["product"] in ("player", "editor"):
                    for world in ("gate", "lamp"):
                        name = "worlds/" + m20.digest(world.encode()) + ".json"
                        changes.append(dict(path=name,
                            old=dict(path=name, sha256=previous["worlds"][world]["content_sha256"]),
                            new=dict(path=name, sha256=current["worlds"][world]["content_sha256"])))
                delta["packages"][p["filename"]] = dict(product_changes=changes)
            check_history(report, current, baseline, delta)
            for row in previous["packages"]:
                self.assertEqual(m20.file_digest(old.parent / row["filename"]), row["artifact_id"])
            for mutate in (lambda r: r["events"][1].update(previous=None),
                           lambda r: r["events"][2].update(operation="promote"),
                           lambda r: r["adjacent"].update(wrong_targets="EXECUTION_FAILED"),
                           lambda r: r["adjacent"]["wrong_previous"].update(error="PERMISSION_DENIED"),
                           lambda r: r["tamper"]["report"].update(preview=True)):
                damaged = deepcopy(report)
                mutate(damaged)
                with self.assertRaises(ValueError):
                    check_history(damaged, current, baseline)
            for world in ("gate", "lamp"):
                for key in ("world_revision", "content_sha256"):
                    damaged = deepcopy(current)
                    damaged["worlds"][world][key] = "0"*64 if stable else previous["worlds"][world][key]
                    del damaged["release_id"]
                    damaged["release_id"] = m20.digest(damaged)
                    with self.assertRaises(ValueError):
                        check_pair(damaged, previous, baseline)
            if stable:
                next(iter(delta["packages"].values()))["product_changes"].append(dict(path="worlds/extra"))
            else:
                change = next(row["product_changes"][0] for row in delta["packages"].values() if row["product_changes"])
                change["new"] = change["old"]
            with self.assertRaises(ValueError):
                check_history(report, current, baseline, delta)
            with self.assertRaises(ValueError):
                trusted_baseline(previous, "causeway" if stable else "estuary")
            with self.assertRaises(ValueError):
                trusted_baseline(current)
            path.write_bytes(m20.encode(dict(lock, release_id=rid)))
            with self.assertRaises(ValueError):
                trusted_baseline(previous)
