"""在隔離 Windows 桌面操作真實 Blender、兩座城市及 CLI。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback
from unittest.mock import patch

from collab_demo import isolated, wait
from demo import ROOT, SOURCE, digest, require, write_json
from m2_demo import WORLDS

sys.path.insert(0, str(ROOT))
from b3d import game, m8_blend, m8_gui, m8_store, m8_sync


class TestWorkspace:
    def __init__(self, out):
        self.out, self.ws = out, out / "workspace"
        self.cfg = dict(workspace=str(self.ws), branch="main")
        self.log = []

    def cli(self, *args):
        command = [sys.executable, "-m", "b3d", *map(str, args), "--json"]
        if args[0] not in ("workspace", "engine", "execute"):
            command.extend(["--workspace", str(self.ws)])
        result = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=660,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        if not result.stdout:
            raise RuntimeError(result.stderr.decode("utf8", "replace")[-2000:])
        reply = json.loads(result.stdout)
        self.log.append({"command": command, "reply": reply})
        require(not result.returncode and reply.get("success"), reply)
        return reply["result"]

    def call(self, operation, target, **params):
        req = m8_gui.packet(self.cfg, "game." + operation, target, params)
        if operation in {"asset.inspect", "player.observe", "asset.verify"}:
            req.pop("options")
        filename = self.out / (req["request_id"] + ".json")
        write_json(filename, req)
        item, = self.cli("execute", "--file", filename)["items"]
        require("error" not in item, item)
        return item

    def prepare(self):
        self.cli("workspace", "init", "m8", "--path", self.ws)
        lighthouse = ROOT / "examples/start/lighthouse.json"
        tower = self.cli("scene", "create", "--name", "Beacon", "--file", lighthouse)
        city = {}
        for world, population in WORLDS.items():
            data = json.loads(SOURCE.read_text(encoding="utf8"))
            data["id"] = world
            data["overrides"][0]["target"] = f"{world}/west/homes/lot-01"
            data["parameters"]["population"]["value"] = population
            src = self.out / (world + ".json")
            write_json(src, data)
            plan = self.cli("world", "plan", world, "--file", src)
            self.cli("world", "build", world, "--plan-id", plan["plan_id"])
            city[world] = self.cli("collab", "status", "--scene", world + "_main")
        paths = {"Beacon": tower["artifacts"]["blend"], **{k:v["blend"] for k,v in city.items()}}
        self.call("asset.import", "Beacon", path=paths["Beacon"], format="blend", scene="Beacon")
        write_json(self.out / "baseline.json", dict(paths=paths, cities=city,
                   sha256={k:digest(path) for k,path in paths.items()}))

    def edit(self, world, base, scale):
        scene = world + "_main"
        target = f"{world}/west/homes/lot-02"
        changed = self.cli("collab", "edit", "--actor", world + "-cli", "--scene", scene,
                           "--object", target, "--field", "scale", "--value", scale,
                           "--base-revision", base["revision"])
        state = self.cli("collab", "status", "--scene", scene)
        require(state["history"][-1]["revision"] == changed["revision"] and
                state["history"][-1]["base_revision"] == base["revision"] and
                state["fields"][target]["scale"] == scale and
                state["fields"][f"{world}/west/homes/lot-01"]["facade"] == "blue", state)
        return dict(base=base["revision"], revision=changed["revision"], scale=scale)

    def run(self):
        baseline = wait(self.out / "baseline.json")
        assets = game.data_root(self.ws, "main") / "assets"
        source = m8_store.read(assets, "Beacon")
        request = m8_gui.packet(self.cfg, "game.blender.attach", "Beacon", {"mode":"interactive"}, source["revision"])
        write_json(self.out / "attach.json", request)
        probe = Path(__file__).with_name("m8_gui_probe.py")
        with patch.object(m8_gui, "launch", partial(m8_gui.launch, probe=probe)):
            conn, = m8_sync.execute(self.ws, request)["items"]
        directory = Path(conn["gui_config"]).parent
        try:
            before = wait(directory / "before.json")
            require(not before["background"] and before["windows"] > 0, before)
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = {w:pool.submit(self.edit, w, baseline["cities"][w], scale)
                        for w, scale in zip(WORLDS, [1.35, 1.65])}
                (directory / "move").touch()
                moved = wait(directory / "moved.json", seconds=110)
                cities = {w:f.result() for w,f in jobs.items()}
            first = m8_store.read(assets, "Beacon")
            require(first["base_revision"] == source["revision"] and
                    moved["position"][0] == before["position"][0]+.125, moved)
            (directory / "paint").touch()
            after = wait(directory / "after.json", seconds=110)
            second = m8_store.read(assets, "Beacon")
            require(second["base_revision"] == first["revision"] and
                    after["id"] == moved["id"] == before["id"] and
                    after["position"] == moved["position"] and after["color"] != before["color"], after)
            self.call("blender.detach", "Beacon", connection_id=conn["connection_id"])
        finally:
            (directory / "stop").touch()
        write_json(self.out / "interactive.json", dict(before=before, moved=moved, after=after,
                   cities=cities, connection=conn["connection_id"], gui_log=str(directory),
                   initial=source["revision"], moved_revision=first["revision"],
                   painted_revision=second["revision"], screenshot=digest(directory / "window.png")))

    def verify(self):
        baseline = wait(self.out / "baseline.json")
        evidence = wait(self.out / "interactive.json")
        assets = game.data_root(self.ws, "main") / "assets"
        after, cities = evidence["after"], evidence["cities"]
        second = m8_store.read(assets, "Beacon", evidence["painted_revision"])
        reopened = m8_blend.import_asset(Path(second["path"]), second["params"])
        lamp = reopened["nodes"][after["id"]]
        require(m8_gui.equal([lamp["matrix"][i] for i in (3,7,11)], after["position"]) and
                m8_gui.equal(reopened["materials"][lamp["materials"][0]]["base_color"], after["color"]), lamp)
        for world, result in cities.items():
            # M2 的 revision 是整個工作空間的日誌截止點，城市事件各有自己的 revision。
            current = self.cli("collab", "status", "--scene", world + "_main")
            require(current["history"][-1]["revision"] == result["revision"], current)
            result["cutoff"] = current["revision"]
            city = self.call("asset.import", world, format="blend", collab_scene=world + "_main",
                             collab_revision=result["cutoff"])
            result["asset_revision"] = city["revision"]
            version = m8_store.read(assets, world)
            reopened = m8_blend.import_asset(Path(version["path"]), version["params"])
            one, two = [reopened["nodes"][f"{world}/west/homes/lot-0{i}"] for i in (1,2)]
            result["blue"] = reopened["materials"][one["materials"][0]]["base_color"]
            require(one["source"]["facade"] == "blue" and result["blue"][2] > result["blue"][0], one)
            original = m8_blend.import_asset(Path(baseline["paths"][world]), {})
            old = original["nodes"][f"{world}/west/homes/lot-02"]
            require(m8_gui.equal(two["matrix"][10], old["matrix"][10] * result["scale"]), two)
        hashes = {k:digest(path) for k,path in baseline["paths"].items()}
        require(hashes == baseline["sha256"], "原始場景曾被覆寫。")
        write_json(self.out / "gui.json", dict(evidence, case="M08-A01", scope="Blender GUI + M2",
                   sha256=hashes, mapping=second["source_map"][after["id"]]))


def main():
    if len(sys.argv) == 3 and sys.argv[-1].startswith("B3D_A04_"):
        test = TestWorkspace(Path(sys.argv[1]))
        try:
            test.run()
        except Exception:
            (test.out / "error.txt").write_text(traceback.format_exc(), encoding="utf8")
            raise
        finally:
            write_json(test.out / "operations.json", test.log)
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "demo/m8/gui")
    out = parser.parse_args().out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="run-", dir=out))
    print(out, flush=True)
    test = TestWorkspace(out)
    test.prepare()
    write_json(out / "preparation.json", test.log)
    isolated(out, Path(__file__).resolve())
    test.verify()
    write_json(out / "verification.json", test.log)
    print(out / "gui.json")


if __name__ == "__main__":
    main()
