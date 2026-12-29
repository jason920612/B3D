"""只用原封編輯器的操作協議進城，驗證藍牆位置、角色阻擋及原包玩家的畫面。"""
import argparse
import json
import math
from pathlib import Path
import subprocess

from m20_dock_profile import SYSTEM, WINDOWS, digest, require, stage
from m20_island_route import capabilities


def run(index, pin, out, source):
    require(digest(index) == pin, "發行索引不符")
    data = json.loads(index.read_bytes())
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    root = out / "session"
    root.mkdir(mode=0o700)

    def verify(role):
        row, = [r for r in data["packages"] if r["platform"] == SYSTEM and r["product"] == role]
        stage(index, pin, row, index.parent / row["filename"], out / role)

    verify("editor")
    verify("player")
    host = out / "editor/.runtime/game/build/b3d-game.exe"
    player = out / "player" / ("b3d-player.exe" if WINDOWS else "b3d-player")
    caps = json.loads(subprocess.check_output([player, "--capabilities"], timeout=30))
    result = dict(platform=SYSTEM, release_id=data["release_id"], index_sha256=pin,
                  host_sha256=digest(host), player_sha256=digest(player),
                  island_sha256=capabilities(caps, source), states={})
    count = 0

    def call(op, target, **params):
        nonlocal count
        count += 1
        request = dict(protocol="1.0", request_id="city-" + str(count), operation="game." + op,
                       workspace="island", branch="main", targets=[target], parameters=params)
        proc = subprocess.run([host, "--root", root], input=json.dumps(request).encode() + b"\n",
                              cwd=out, timeout=90, capture_output=True)
        answer = json.loads(proc.stdout)
        with (out / "commands.jsonl").open("a", encoding="utf8") as log:
            log.write(json.dumps(dict(request=request, reply=answer), ensure_ascii=False) + "\n")
        require(not proc.returncode and answer["success"], (op, answer.get("error")))
        return answer["result"]["items"][0]

    def note(name, obs):
        result["states"][name] = {k: obs[k] for k in ("tick", "position_m", "speed_mps",
                                                       "driving", "grounded", "blocked")}
        print(name, obs["tick"], obs["position_m"], flush=True)

    instance = call("play.start", "city-walk", seed=42)["instance_id"]
    roads = ["road/span-" + str(i) for i in range(60)]
    houses = [f"city/west/homes/lot-{i:02d}" for i in range(1, 11)]
    entities = call("play.entities", instance, expected_tick=0, entity_ids=roads + houses + ["Beacon_Lamp"])
    require(entities["island"] == caps["island"], "編輯器和玩家地圖版本不符")
    nodes = entities["entities"]
    for key in roads + houses:
        n = nodes[key]
        require(n["visible"] and n["source"]["generation_key"] == key, key)
        expected = caps["island"]["road_collider"] if key in roads else dict(center_m=n["position_m"], size_m=[8]*3)
        require(n["collision"] == expected, key + " 碰撞盒不同")
    wall = nodes[houses[0]]
    require(wall["source"]["facade"] == "blue" and wall["position_m"][:2] == [300, 46], "藍牆生成鍵")
    result.update(roads=len(roads), houses=len(houses), wall=wall["collision"], entity=houses[0])

    # The bot starts at the harbour. Take over while it is still driving.
    obs = call("play.run", instance, ticks=1150, trace=False)["observation"]
    note("approach", obs)
    require(obs["driving"], "尚未上車")
    bound = call("player.bind", instance, player_id="p1", controller="cli", until_tick=3600)
    seq = bound["next_input_seq"]

    def act(name, value, ticks):
        nonlocal obs, seq
        while ticks:
            n = min(ticks, bound["future_window"])
            for i in range(n):
                reply = call("input.submit", instance, player_id="p1", input_seq=seq,
                             target_tick=obs["tick"]+i+1, actions=[dict(action=name, value=value)])
                require(reply["accepted"], name)
                seq += 1
            obs = call("play.step", instance, ticks=n, expected_tick=obs["tick"])["observation"]
            ticks -= n

    for _ in range(4):
        act("brake", 1.0, 90)
        if abs(obs["speed_mps"]) <= .1:
            break
    note("park", obs)
    require(abs(obs["speed_mps"]) <= .5, "未停妥")
    act("interact", True, 1)
    note("exit", obs)
    require(not obs["driving"] and obs["position_m"][1] > 32, "無法下車")
    x = obs["position_m"][0]
    require(280 < x < 320, "錯過城市")
    act("move", [0, 1 if x < 300 else -1], round(abs(x - 300) * 15))
    act("look", [math.pi/10, 0], 5)
    require(abs(obs["position_m"][0] - 300) < .1, "未對準牆面")
    note("face_wall", obs)
    image = out / "wall.bmp"
    snapshot = json.loads(subprocess.check_output(
        [player, "--root", root, "--instance", instance, "--snapshot", "--backend", "software",
         "--capture", image, "--capture-tick", str(obs["tick"])], cwd=out, timeout=90))
    require(snapshot["tick"] == obs["tick"] and snapshot["renderer"]["capture"]["sha256"] == digest(image),
            "畫面與觀測步數不符")
    result["wall_capture_sha256"] = digest(image)
    act("move", [0, 1], 24)
    note("rail", obs)
    require(obs["grounded"] and obs["blocked"] and abs(obs["position_m"][1] - 34.62) < .01,
            "未被道路護欄阻擋")
    act("jump", True, 1)
    act("move", [0, 1], 30)
    note("jump", obs)
    require(not obs["grounded"] and obs["position_m"][2] > .72 and obs["position_m"][1] > 35,
            "未越過道路護欄")
    act("move", [0, 1], 120)
    note("contact", obs)
    edge = wall["collision"]["center_m"][1] - wall["collision"]["size_m"][1]/2
    require(obs["grounded"] and obs["blocked"] and abs(edge - obs["position_m"][1] - .30) < .01,
            "未在膠囊半徑內停下")
    act("move", [0, -1], 15)
    note("retreat", obs)
    require(not obs["blocked"] and obs["grounded"] and obs["position_m"][1] < edge - 1.2,
            "未能退離")
    call("play.stop", instance)
    verify("player")
    verify("editor")
    result.update(commands=count, commands_sha256=digest(out / "commands.jsonl"))
    with (out / "result.json").open("x", encoding="utf8", newline="\n") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("--index-sha256", required=True)
    parser.add_argument("--island", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.index.resolve(), args.index_sha256, args.output.resolve(), args.island)
