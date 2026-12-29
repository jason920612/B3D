"""透過 M10 與 M12 的公開原生操作驗證駕車往返、存檔及人口重建。"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--exe", type=Path, default=Path(".runtime/game/build/b3d-game.exe"))
    cli.add_argument("--time-scale", type=int, default=300)
    args = cli.parse_args()
    host = args.exe.resolve(strict=True)
    destination = Path(".runtime/m12").resolve()
    destination.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="play-", dir=destination))
    print(run, flush=True)
    for src in [host, *host.parent.glob("*.dll")]:
        shutil.copy2(src, run / src.name)
    exe = run / host.name
    root = run / "workspace"
    world = "island.relight"
    environment = {"start_hour": 12, "time_scale": args.time_scale}

    def call(op, target=world, **params):
        q = dict(protocol="1.0", request_id=f"relight-{time.time_ns()}", operation="game." + op,
                 targets=[target], parameters=params)
        p = subprocess.run([exe, "--root", root], input=json.dumps(q) + "\n", text=True,
                           encoding="utf-8", capture_output=True, timeout=600)
        response = json.loads(p.stdout)
        with (run / "requests.jsonl").open("a", encoding="utf-8") as log:
            print(json.dumps(dict(request=q, response=response, exit_code=p.returncode)), file=log)
        assert p.returncode == 0 and response["success"], str(response)[:800]
        result = response["result"]
        return result["items"][0] if "items" in result else result

    plan = call("world.plan", region=[-1, -1, 3, 1], workers=2)
    first = call("world.build", plan_id=plan["plan_id"])["revision"]
    landing = call("world.inspect", summary=True, positions=[[-7.38, 32, -1.e-16]])["positions"][0]
    assert landing["position"]["cell"][2] == "-1"
    assert 255.999999999 < landing["position"]["local"][2] < 256
    stream = call("runtime.create", fixture="counter", seed=42)["instance_id"]
    player = call("play.start", seed=42, stream_instance_id=stream, environment=environment)["instance_id"]
    result = call("play.run", player, trace=True, ticks=36000)
    obs = result["observation"]
    assert obs["returned"] and obs["beacon"] and obs["rewards"] == 1 and result["policy"]["done"], obs
    state = call("world.inspect", stream, residency=True)
    assert state["tick"] == result["tick"] and state["revision"] == first, state.get("tick")
    checkpoints, weather = [], set()
    with Path(result["trace"]).open(encoding="utf-8") as trace:
        next(trace)
        for frame in map(json.loads, trace):
            o = frame["observation"]
            weather.add(o["weather"])
            for event in frame["events"]:
                if event["type"] == "region.crossed":
                    assert o["driving"] and event["result"] == "ready"
                    checkpoints.append(dict(tick=frame["tick"], speed=o["speed_mps"], boundary_m=event["target"],
                                            cell=f'{int(o["position_m"][0] // 256)},0'))
    assert len(checkpoints) >= 4 and {"rain", "night"} <= weather, (checkpoints, weather)
    logs = root / "world-stream" / sha256(stream.encode()).hexdigest() / "logs"
    events = {}
    for file in logs.glob("*.json"):
        raw = file.read_bytes()
        assert sha256(raw).hexdigest() == file.stem
        for record in json.loads(raw):
            assert record["revision"] == first and record["tick"] not in events
            events[record["tick"]] = record
    active = set()
    for tick in range(1, result["tick"] + 1):
        active.update(events[tick]["activated"])
        active.difference_update(events[tick]["unloaded"])
        for point in checkpoints:
            if point["tick"] == tick:
                assert point["cell"] in active
                point["active"] = sorted(active)
    sample = call("world.sample", stream, positions=[obs["position_m"]], fields=["climate"],
                  environment=environment, tick=result["tick"])["samples"][0]
    assert sample["climate"] == obs["climate"]
    save = call("play.save", player)
    plan = call("world.plan", parameters={"population": 1200})
    revision = call("world.build", plan_id=plan["plan_id"])["revision"]
    city = call("world.inspect", cells=["1,0"])["cells"][0]
    homes = [e for e in city["entities"] if e["kind"] == "building"]
    assert len(homes) == 12 and any(e["entity_id"] == "city/west/homes/lot-01" and e["facade"] == "blue" for e in homes)
    restored = call("play.restore", save["snapshot_id"])["instance_id"]
    after = call("player.observe", restored, player_id="p1")
    assert after["beacon"] and after["rewards"] == 1 and not after["fuses"]
    assert call("world.inspect", stream, residency=True)["revision"] == first
    orphan = call("world.plan", parameters={"population": 0})
    assert any(c.get("reason") == "orphan_override" for c in orphan["conflicts"])
    assert call("world.inspect", summary=True)["revision"] == revision
    report = dict(executable=sha256(exe.read_bytes()).hexdigest(), world=world, original=first, rebuilt=revision,
                  stream_instance_id=stream, tick=result["tick"], checkpoints=checkpoints,
                  weather=sorted(weather), save_id=save["snapshot_id"], rewards=after["rewards"],
                  beacon=after["beacon"], buildings=len(homes), blue_wall=True, orphan=True)
    (run / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
