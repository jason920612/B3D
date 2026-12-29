"""以編譯後的 M14 CLI 查核雙世界自主步行與單線橋預約。"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from math import dist
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


def require(value, label):
    if not value:
        raise AssertionError(label)


def invoke(exe, targets, params, folder, name, error=None):
    packet = dict(protocol="1.0", operation="game.crowd.simulate", request_id=name,
                  targets=targets, parameters=params)
    with TemporaryDirectory(prefix="npc-") as root:
        run = subprocess.run([str(exe), "--root", root], input=json.dumps(packet) + "\n",
                             capture_output=True, text=True, encoding="utf8", timeout=600)
    raw = run.stdout.encode()
    (folder / (name + ".json")).write_bytes(raw)
    require(raw, run.stderr)
    reply = json.loads(raw)
    if error:
        require(not reply["success"] and reply["error"]["code"] == error, reply.get("error"))
        return
    require(reply["success"] and run.returncode == 0, (reply.get("error"), run.stderr))
    items = reply["result"]["items"]
    require([i["target"] for i in items] == targets, name)
    return items, sha256(raw).hexdigest()


def walk(exe, folder):
    params = dict(scenario="island.walk", ticks=4200, blocked_instances=["closed"], restore_tick=90)
    worlds, digest = invoke(exe, ["closed", "normal"], params, folder, "walk")
    closed, normal = worlds
    require(normal["tile_digests"] == closed["tile_digests"] and len(normal["tile_digests"]) == 3,
            "different navigation inputs")
    require(closed["blocked"] and closed["detour"] and not normal["blocked"] and not normal["detour"],
            "closure isolation")
    require(set(closed["initial"]["rejected"]) == {"block_digest", "block_revision"}
            and closed["initial"]["late_tick"] == 20 and closed["initial"]["status"] == "partial"
            and closed["initial"]["missing"] == ["1,0"], "late route or missing cell")
    require(not normal["initial"]["rejected"] and normal["initial"]["status"] == "complete",
            "control invalidated")
    require(closed["wait_ticks"] > 0 and normal["wait_ticks"] == 0, "no safe pause")
    require(closed["tick"] > normal["tick"], "late route ignored")
    for row in worlds:
        trace = row["trace"]
        require(row["complete"] and row["tick"] == len(trace) and row["bridge"] == closed["bridge"],
                "incomplete route")
        previous = [252.5, 32.5, 0]
        owner = "0,0"
        transfers = []
        bypass = False
        for i, (tick, pos, cell, intent, applied, blocked, support) in enumerate(trace, 1):
            require(tick == i and support == "road" and cell == f"{int(pos[0] // 256)},0", tick)
            if cell != owner:
                transfers.append(dict(tick=tick, **{"from": owner}, to=cell))
                owner = cell
            delta = [a-b for a,b in zip(pos,previous)]
            require(dist(delta, applied) < 1e-8 and dist(pos, previous) <= 4/60+1e-6, "sweep")
            require(dist([v/60 for v in intent[:2]], [a+b for a,b in zip(applied[:2], blocked[:2])])
                    < 1e-7, "feedback")
            require(31.49 <= pos[1] <= 32.51 and abs(pos[2]) < 1e-5, "off road")
            if row["blocked"]:
                if tick < 90:
                    require(pos[0] <= 255.501, "crossed before load")
                if 395 <= pos[0] <= 405:
                    require(pos[1] < 31.8, "entered closure")
                    bypass = True
            else:
                require(abs(pos[1]-32.5) < 1e-7, "control detoured")
            previous = pos
        require(dist(previous, [515.5,32.5,0]) < .001 and bypass == row["detour"], "wrong destination")
        require([t["to"] for t in transfers] == ["1,0","2,0"] and row["crossings"] == transfers,
                "ownership")
    return dict(request=params, response_sha256=digest, worlds=[
        {k:v for k,v in w.items() if k != "trace"} for w in worlds])


def bridge(exe, folder):
    params = dict(scenario="island.bridge", ticks=30000, per_side=20, fallen_tick=35, clear_tick=435)
    items, digest = invoke(exe, ["river"], params, folder, "bridge")
    row, = items
    grants = row["grants"]
    require(row["complete"] and row["exited"] == len(grants) == 40 and row["river_x_m"] == 400
            and row["center_y_m"] == 32, "unfinished crossing")
    require(row["blocked_ticks"] == 400 and row["expired_held_ticks"] > 0, "lease expiration")
    require(row["sweeps"] == row["tick"]-1 and grants[0]["entry_tick"] < 35
            and grants[0]["exit_tick"] >= 435, "obstruction timeline")
    require({g["entity"] for g in grants} == {f"{side}{n}" for side in "AB" for n in range(100,120)},
            "missing or duplicate actor")
    prior = 1
    for g in grants:
        sign = 1 if g["entity"].startswith("A") else -1
        require(prior == g["start_tick"] and g["wait_ticks"] == prior-1
                and prior < g["entry_tick"] < g["exit_tick"], "overlap or gap")
        require(g["support_id"] == "road" and g["direction"] == sign and
                sign*(g["start_m"][0]-400) <= -11 and sign*(g["end_m"][0]-400) > 10.29,
                "wrong side")
        require(abs(g["end_m"][1]-32) < .25 and dist(g["start_m"], g["end_m"])
                <= (g["exit_tick"]-prior)*4/60+1e-6, "displacement")
        prior = g["exit_tick"]
    return dict(request=params, response_sha256=digest, world=row)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--host", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    host = args.host.resolve(strict=True)
    args.out.mkdir(parents=True, exist_ok=False)
    for i, bad in enumerate([dict(blocked_instances=["other"], scenario="island.walk"),
                             dict(fallen_tick=40, clear_tick=39, scenario="island.bridge"),
                             dict(per_side=21, scenario="island.bridge")]):
        invoke(host, ["one"], dict(bad, ticks=100), args.out, f"bad{i}", "INVALID_ARGUMENT")
    report = dict(host_sha256=sha256(host.read_bytes()).hexdigest(), negative_cases=3)
    with ThreadPoolExecutor(2) as pool:
        cases = {fn.__name__:pool.submit(fn, host, args.out) for fn in (walk, bridge)}
        for key, job in cases.items():
            report[key] = job.result()
    (args.out / "summary.json").write_text(json.dumps(report, indent=2)+"\n",encoding="utf8",newline="\n")
    print("walk", [w["tick"] for w in report["walk"]["worlds"]], "bridge", report["bridge"]["world"]["tick"])
