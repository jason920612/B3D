"""M12-A04 在獨立原生工作區重播環境，保留封包、帳本與逐時曲線。"""
import argparse
from datetime import datetime
from hashlib import sha256
import json
from math import log2
import os
from pathlib import Path
import platform
import subprocess
import time


def current_host(exe, root):
    """核對本次工作區的原生 --host 程序，不能把一次性 CLI 的 PID 當成宿主。"""
    import psutil
    found = []
    for proc in psutil.process_iter(["name"]):
        if (proc.info["name"] or "").lower() != exe.name.lower():
            continue
        try:
            if not exe.samefile(proc.exe()):
                continue
            args = proc.cmdline()
            if len(args) == 4 and args[1:3] == ["--host", "--root"] and root.samefile(args[3]):
                found.append(proc)
        except (psutil.Error, OSError):
            continue
    if len(found) != 1:
        raise RuntimeError(f"Expected exactly one host for this workspace, got {len(found)}")
    return found[0]


def chart(rows, path):
    lines = ['<svg xmlns="http://www.w3.org/2000/svg" width="820" height="360">',
             '<rect width="820" height="360" fill="#0b1b30"/>']
    for i, (field, label, color) in enumerate([
            ("illuminance_lux", "Illuminance (lux)", "#ffc865"),
            ("rain_mm_h", "Rain (mm/h)", "#81d3ff")]):
        top = 34 + i * 156
        peak = max(row[field] for row in rows)
        points = " ".join(f'{40+j*30},{top+110-row[field]*100/max(peak,1):.3f}'
                          for j, row in enumerate(rows))
        lines.extend([
            f'<text x="40" y="{top}" fill="{color}">{label} / max {peak:.2f}</text>',
            f'<path d="M40,{top+110}h720" stroke="#55788a"/>',
            f'<polyline points="{points}" stroke="{color}" stroke-width="3" fill="none"/>'])
    for hour in range(0, 25, 3):
        lines.append(f'<text x="{40+hour*30}" y="330" fill="white">{hour:02}:00</text>')
    path.write_text("\n".join(lines+["</svg>"]), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, default=Path(".runtime/m12/env/b3d-game.exe"))
    parser.add_argument("--out", type=Path, default=Path(".runtime/m12") /
                        datetime.now().strftime("environment-%Y%m%d-%H%M%S-%f"))
    parser.add_argument("--full", action="store_true", help="建置共用 64×64 地圖")
    parser.add_argument("--verify-host", action="store_true", help="核對 Windows 宿主退出及接手，需要 psutil")
    parser.add_argument("--capture", action="store_true", help="由 M11 擷取同一視角的日夜與雨時照明")
    parser.add_argument("--lighting-exe", type=Path, help="使用獨立 M11 建置擷取同視角畫面")
    args = parser.parse_args()
    if args.verify_host and (os.name != "nt" or not __debug__):
        parser.error("--verify-host requires Windows and enabled checks")
    args.out.mkdir(parents=True, exist_ok=False)
    root = args.out/"workspace"
    executable = args.exe
    world = "island.relight"
    serial = 0

    def call(operation, target, **parameters):
        nonlocal serial
        serial += 1
        request = dict(protocol="1.0", request_id=f"a04-{serial}", operation="game."+operation,
                       targets=[target], parameters=parameters)
        result = subprocess.run([executable, "--root", root], input=json.dumps(request)+"\n",
                                capture_output=True, text=True, encoding="utf-8", timeout=300)
        if not result.stdout:
            raise RuntimeError((result.returncode, result.stderr, request))
        response = json.loads(result.stdout)
        with (args.out/"protocol.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps([request, response])+"\n")
        if not response["success"]:
            raise RuntimeError((request, response))
        return response["result"]

    def create():
        return call("runtime.create", world, fixture="counter")["items"][0]["instance_id"]

    def stream(tick, release=False):
        source = dict(source_id="weather")
        source.update(dict(action="release") if release else dict(cells=["0,0"]))
        out = call("world.stream", run, tick=tick, budget={"min_resident_ticks": 0}, sources=[source])
        assert out["committed"] and out["tick"] == tick, out
        assert out["active"] == ([] if release else ["0,0"]), out
        if release:
            assert out["unloaded"] == ["0,0"], out

    basin = [f"{x},{y}" for y in range(-1, 2) for x in range(3)]
    plan = call("world.plan", world, **({"region": [-32, -32, 31, 31]} if args.full else {"cells": basin}))
    build = call("world.build", world, plan_id=plan["plan_id"])
    run = create()
    reference = create()
    dry = create()
    points = [[128, 128, 1], [400, 128, 0], [128, -50, 0], [128, 384, 2], [1e5, 0, 0]]
    settings = dict(start_date="2026-06-21", latitude=24, time_scale=60, tick_hz=60,
                    basin_cells=basin, water_m3=8000, traffic_demand=6)

    def sample(instance, tick, **params):
        return call("world.sample", instance, positions=points, tick=tick, **params)

    stream(1)
    start = sample(run, 0, environment=settings)
    assert start["samples"][-1]["status"] == "incomplete"
    vegetation = next(s for s in start["samples"][:-1] if s["ecology"]["trees"])
    tree = vegetation["ecology"]["trees"][0]
    events = [dict(action="harvest", event_id="cut", tick=300,
                   cell_id=vegetation["cell_id"], entity_id=tree),
              dict(action="close", event_id="barrier", tick=600, cell_id="1,0"),
              dict(action="open", event_id="resume", tick=4200, cell_id="1,0")]
    hourly = []
    restart = None
    for hour in range(25):
        if hour == 12:
            stream(2, True)
            if args.verify_host:
                old = current_host(executable, root)
                before = call("world.inspect", run, residency=True)
                if before["active"] or before["tick"] != 2 or not old.is_running():
                    raise RuntimeError("Unexpected residency or host change before idle")
                started = time.monotonic_ns()
                old.wait(timeout=30)
                elapsed = time.monotonic_ns()-started
                if old.is_running():
                    raise RuntimeError("Old host did not exit")
                after = call("world.inspect", run, residency=True)
                new = current_host(executable, root)
                if new.pid == old.pid or after != before:
                    raise RuntimeError("New host did not recover exactly the unloaded checkpoint")
                restart = dict(old_pid=old.pid, new_pid=new.pid, idle_ns=elapsed,
                               stream_tick=after["tick"], active=after["active"],
                               state_sha256=sha256(json.dumps(after, sort_keys=True).encode()).hexdigest())
            else:
                time.sleep(6)
        if hour == 13:
            stream(3)
            if args.verify_host:
                if current_host(executable, root) != new or not new.is_running():
                    raise RuntimeError("Different host at reload")
                restart.update(reload_tick=3, reload_pid=new.pid)
        due = [e for e in events if (hour-1)*3600 < e["tick"] <= hour*3600]
        result = sample(run, hour*3600, events=due, **({"near_cells": []} if hour == 12 else {}))
        ledger = result["ledger"]
        assert ledger["traffic_error"] == ledger["ecology_error"] == 0
        assert ledger["peak_error_m3"] <= (ledger["initial_m3"] + ledger["rain_m3"])*1e-5
        hourly.append(dict(tick=result["tick"], **result["samples"][0]["climate"], ledger=ledger))
        if hour:
            trees = next(s["ecology"] for s in result["samples"] if s["cell_id"] == vegetation["cell_id"])
            assert tree not in trees["trees"] and trees["harvested"] == [tree]
            assert result["samples"][1]["traffic"]["closed"] == (hour == 1)
        if hour == 12:
            assert result["samples"][0]["traffic"]["mode"] == "far"
        if hour == 13:
            assert result["samples"][0]["traffic"]["mode"] == "near"
    assert min(s["illuminance_lux"] for s in hourly) == 0 < max(s["illuminance_lux"] for s in hourly)
    assert min(s["rain_mm_h"] for s in hourly) == 0 < max(s["rain_mm_h"] for s in hourly)
    assert ledger["departures"] and ledger["transfers"] and ledger["births"] and ledger["deaths"]
    assert ledger["harvests"] == 1
    baseline = sample(reference, 86400, events=events, environment=settings)
    for key in ("ledger", "samples", "event_cursor", "minute", "revision"):
        assert baseline[key] == result[key], key
    assert sample(run, 0) == start
    assert sample(run, 86400, events=events) == result
    noon = sample(dry, 0, environment=dict(settings, weather="dry", water_m3=0, start_hour=12))
    assert noon["minute"] == 0 and noon["samples"][0]["climate"]["sun_direction"] == hourly[12]["sun_direction"]
    zero = sample(dry, 86400)["ledger"]
    assert all(zero[key] == 0 for key in ("initial_m3", "rain_m3", "stored_m3", "peak_error_m3"))
    chart(hourly, args.out/"climate.svg")
    summary = dict(case="M12-A04", platform=platform.platform(), executable=sha256(args.exe.read_bytes()).hexdigest(),
                   revision=build["revision"], full=args.full, settings=settings, events=events,
                   hourly=hourly, ledger=ledger, empty=zero)
    if restart:
        summary["host_restart"] = restart
    if args.capture or args.lighting_exe:
        if args.lighting_exe:
            root = args.out/"lighting"
            executable = args.lighting_exe
            run = create()
        summary["lighting_executable"] = sha256(executable.read_bytes()).hexdigest()
        summary["captures"] = {}
        daylight = [r for r in hourly if r["illuminance_lux"] > 0]
        for label, row in [("midnight", hourly[0]), ("noon", hourly[12]),
                           ("rain", max(daylight, key=lambda r: r["rain_mm_h"]))]:
            # 相機、網格和 M6 快照相同，日間共用曝光，雲層提升散射天光比例。
            lighting = {k: v for k, v in row.items() if k not in {"tick", "ledger"}}
            lux = row["illuminance_lux"]
            cloud = row["cloud_cover"]
            ev = -log2(hourly[12]["illuminance_lux"] / 3.) if lux else -1.
            lights = [dict(id="sun", kind="directional", unit="lx", intensity=lux,
                           direction=[-v for v in row["sun_direction"]]),
                      dict(id="sky", kind="sky", unit="cd/m2", intensity=.15+lux*(.09+.18*cloud),
                           color=[.38+.35*cloud, .66+.13*cloud, 1.-.12*cloud])]
            capture = call("render.capture", world, width=512, height=288, planes=["scene_linear", "color"],
                           views=[dict(world_id=world, instance_id=run, tick=0, camera_id="main")],
                           shading="lit", environment=lighting, lighting=dict(exposure_ev=ev, cut=True, lights=lights))
            plane = capture["items"][0]["planes"]["color"]
            pixels = (root/plane["path"]).read_bytes()
            assert sha256(pixels).hexdigest() == plane["digest"]
            (args.out/f"{label}.png").write_bytes(pixels)
            summary["captures"][label] = dict(tick=row["tick"], exposure_ev=ev,
                                               task_id=capture["task_id"], sha256=plane["digest"])
        assert summary["captures"]["noon"]["sha256"] != summary["captures"]["midnight"]["sha256"]
    (args.out/"report.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(dict(output=str(args.out), ledger=ledger)))


if __name__ == "__main__":
    main()
