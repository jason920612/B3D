"""只在暫存工作空間以文字封裝演練通道，不啟動遊戲或讀取實際候選。"""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b3d import game, m20, m20_archive, store
from scripts.m20_candidate import call, channels
from scripts.m20_channel_pair import check_history, check_pair


def package(root, version):
    worlds = {"coast": dict(source="embedded", world_revision="1"*64)}
    files = {}
    for world in ("gate", "lamp"):
        payload = (world + version).encode()
        files["worlds/" + m20.digest(world.encode()) + ".json"] = payload
        worlds[world] = dict(source="game.asset.compile", world_revision=m20.digest([version, world]),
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
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ws = root / "workspace"
            store.init(ws, "兩版三世界")
            previous = package(root / "prior", "prior")
            current = package(root / "new", "new")
            old = root / "prior/index.json"
            baseline = dict(release_id=previous["release_id"],
                            evidence_sha256={"packages/index.json":m20.digest(previous)})
            rid = current["release_id"]
            folder = game.data_root(ws, "main") / "release" / rid
            folder.parent.mkdir(parents=True)
            (root / "new").rename(folder)
            call(ws, "verify", dict(release_id=rid), targets=current["targets"])
            first = dict(release_id=rid, index_path=folder / "index.json")
            with patch("scripts.m20_channel_pair.causeway_baseline", return_value=baseline):
                report = channels(ws, {}, first, targets=current["targets"], previous_index=old)
            delta = dict(current=rid, previous=previous["release_id"], packages={})
            for p in current["packages"]:
                changes = []
                if p["product"] in ("player", "editor"):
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
            for key in ("world_revision", "content_sha256"):
                damaged = deepcopy(current)
                damaged["worlds"]["gate"][key] = previous["worlds"]["gate"][key]
                del damaged["release_id"]
                damaged["release_id"] = m20.digest(damaged)
                with self.assertRaises(ValueError):
                    check_pair(damaged, previous, baseline)
            change = next(row["product_changes"][0] for row in delta["packages"].values() if row["product_changes"])
            change["new"] = change["old"]
            with self.assertRaises(ValueError):
                check_history(report, current, baseline, delta)
