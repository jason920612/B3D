"""沿用真實 GUI 產生的兩個燈塔版，核對雙實例的狀態與離屏畫面。"""
import argparse
import ctypes
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import traceback

from check_m8_gui import ROOT, TestWorkspace, digest, game, isolated, m8_gui, m8_store, require, write_json


def compile_sources(source, out):
    test = TestWorkspace(source)
    evidence = json.loads((source / "gui.json").read_text("utf8"))
    cities = [dict(asset_id=key, revision=data["asset_revision"],
                   transform=[1,0,0,1000 * i, 0,1,0,0, 0,0,1,0, 0,0,0,1])
              for i,(key,data) in enumerate(evidence["cities"].items(), 1)]
    manifests = []
    test.out = out
    for revision in ("moved_revision","painted_revision"):
        sources = [dict(asset_id="Beacon", revision=evidence[revision]), *cities]
        result = test.call("asset.compile", "island", sources=sources, private=True)
        manifests.append(result["manifest_digest"])
    write_json(out / "compiles.json", test.log)
    require(manifests[0] != manifests[1], manifests)
    return manifests


def run(out):
    config = json.loads((out / "config.json").read_text("utf8"))
    source = Path(config["source"])
    binary = Path(config["binary"])
    evidence = json.loads((source / "gui.json").read_text("utf8"))
    root, workspace = game._scope(source / "workspace", "main")
    tower = m8_store.read(root / "assets", "Beacon", evidence["moved_revision"])
    camera = "Beacon::" + tower["asset"]["metadata"]["camera"]
    lamp = "Beacon::" + evidence["after"]["id"]
    world = "island"

    def play(operation, target, **params):
        request = m8_gui.packet(dict(workspace=workspace, branch="main"),
                                "game." + operation, target, params)
        request.pop("options")
        request["request_id"] = request["request_id"].replace("gui_", "game_", 1)
        proc = subprocess.run([binary, "--root", root], cwd=binary.parent,
                              input=(json.dumps(request) + "\n").encode(), capture_output=True,
                              timeout=150, creationflags=subprocess.CREATE_NO_WINDOW)
        reply = json.loads(proc.stdout)
        with (out / "requests.jsonl").open("a", encoding="utf8") as log:
            log.write(json.dumps([request, reply], ensure_ascii=False)+"\n")
        require(not proc.returncode and reply["success"], reply)
        item, = reply["result"]["items"]
        require("error" not in item, item)
        return item

    def capture(observation):
        view = dict(world_id=world, instance_id=observation["instance_id"],
                    tick=observation["tick"], camera_id=camera)
        manifest = play("render.capture", world, views=[view], width=880, height=660,
                        manifest_digest=observation["manifest_digest"], allow_degraded=True,
                        shading="unlit", planes=["color","instance_id","scene_linear"])["manifest"]
        require(manifest["module_lock"]["manifest_digest"] == observation["manifest_digest"], manifest)
        lamp_id, = [entry["id"] for entry in manifest["mapping"] if entry["entity_id"] == lamp]
        planes = manifest["planes"]
        for info in planes.values():
            require(digest(root / info["path"]) == info["digest"], info)
        ids = (root / planes["instance_id"]["path"]).read_bytes()
        linear = (root / planes["scene_linear"]["path"]).read_bytes()
        hits = [i for i, (key,) in enumerate(struct.iter_unpack("<I", ids)) if key == lamp_id]
        samples = [struct.unpack_from("<4e", linear, i*8)[:3] for i in hits]
        require(samples, "燈頭無命中像素，無法判定改色。")
        entity = m8_gui.pick(root, manifest, observation["instance_id"], "Beacon",
                             evidence["moved_revision"] if observation["manifest_digest"] == old
                             else evidence["painted_revision"], hits[0] % 880, hits[0] // 880)
        require(entity == evidence["after"]["id"], entity)
        return dict(view=view, lamp_pixels=len(samples), lamp_color=samples[0],
                    image=str(root / planes["color"]["path"]), digest=planes["color"]["digest"],
                    manifest=manifest["manifest_path"])

    manifests = config["manifests"]
    old, new = manifests
    runs = []
    rows = []
    title = ""
    try:
        for mode in ("windowed", "headless"):
            item = play("play.start", world, mode=mode, manual=True, manifest_digest=old, seed=42)
            run_id = item["instance_id"]
            runs.append(run_id)
            if mode == "windowed":
                title = "B3D Island | " + run_id
                deadline = time.monotonic() + 45
                user = ctypes.windll.user32
                user.FindWindowW.restype = ctypes.c_void_p
                user.IsWindowVisible.argtypes = [ctypes.c_void_p]
                while not user.IsWindowVisible(user.FindWindowW(None, title)):
                    require(time.monotonic() < deadline, "找不到對應試玩視窗 " + title)
                    time.sleep(.1)
            play("player.bind", run_id, player_id="p1", controller="cli", until_tick=120)
            play("input.submit", run_id, player_id="p1", input_seq=1, target_tick=1,
                 actions=[dict(action="move", value=[1,0])])
        play("play.update", runs[0], manifest_digest=new, target_tick=3)
        for tick, steps in ((2,2),(3,1)):
            states = [play("play.step", run, expected_tick=tick-steps, ticks=steps)["observation"]
                      for run in runs]
            require([s["manifest_digest"] for s in states] == [new if tick == 3 else old,old], states)
            for key in ("position_m","yaw_rad","pitch_rad","grounded","driving","stage","beacon","tick"):
                require(states[0][key] == states[1][key], states)
            frames = [capture(s) for s in states]
            rows.append(dict(tick=tick, states=states, frames=frames))
        a,b = rows[0]["frames"]
        c,d = rows[1]["frames"]
        require(a["digest"] == b["digest"] == d["digest"] != c["digest"], rows)
        require(a["lamp_color"] == b["lamp_color"] == d["lamp_color"] != c["lamp_color"], rows)
        require(all(abs(x-y) < .002 for x,y in zip(c["lamp_color"], evidence["after"]["color"])), c)
    finally:
        for run_id in runs:
            play("play.stop", run_id)
    write_json(out / "frames.json", dict(case="M08-A01", source=str(source), binary=digest(binary),
               player=digest(binary.with_name("b3d-island.exe")), title=title,
               instances=runs, manifests=manifests, rows=rows))


def main():
    if len(sys.argv) == 3 and sys.argv[2].startswith("B3D_A04_"):
        out = Path(sys.argv[1])
        try:
            run(out)
        except Exception:
            (out / "error.txt").write_text(traceback.format_exc(), encoding="utf8")
            raise
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="check_m8_gui.py 的 run-* 成果目錄")
    parser.add_argument("--binary", type=Path, default=ROOT / ".runtime/game/build/b3d-game.exe")
    parser.add_argument("--player", type=Path, help="視窗執行檔，預設取宿主同層的 b3d-island.exe")
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    require((source / "gui.json").is_file(), "須先完成 GUI 驗收。")
    binary = args.binary.resolve(strict=True)
    player = (args.player or binary.with_name("b3d-island.exe")).resolve(strict=True)
    out = Path(tempfile.mkdtemp(prefix="frames-", dir=source))
    print(out, flush=True)
    bundle = out / "bin"
    bundle.mkdir()
    shutil.copyfile(binary, bundle / "b3d-game.exe")
    shutil.copyfile(player, bundle / "b3d-island.exe")
    for library in binary.parent.glob("*.dll"):
        shutil.copyfile(library, bundle / library.name)
    shutil.copytree(binary.parent / "shaders", bundle / "shaders")
    write_json(out / "config.json", dict(source=str(source), binary=str(bundle / "b3d-game.exe"),
                                         manifests=compile_sources(source, out)))
    isolated(out, Path(__file__).resolve())
    print(out / "frames.json")


if __name__ == "__main__":
    main()
