"""核對 Windows 專服三輪獨立程序的 M15-A06 本機量測。"""
import argparse
from datetime import datetime
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path
import re
from statistics import median
import sys

if __package__:
    from .m15_timing_report import check, input_summary, summarize
else:
    from m15_timing_report import check, input_summary, summarize


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def fingerprint(game):
    # Mirror network/module.cmake for B3D_SERVER_ONLY. Sort by relative
    # POSIX path even on Windows so CMake's fingerprint stays reproducible.
    sources = [game/"src/batch_workers.hpp", game/"src/fixed_rate.hpp"]
    sources.extend(sorted((path for path in (game/"network").iterdir()
                           if path.suffix in (".hpp", ".cpp") and path.name != "server.cpp"),
                          key=Path.as_posix))
    config = "network.3"
    for feature in ("physics", "play", "world", "animation", "npc", "advanced", "effects"):
        config += ":" + feature
        for path in sorted((game/feature).rglob("*"), key=Path.as_posix):
            if path.suffix not in (".hpp", ".cpp", ".c", ".h"):
                continue
            if feature == "play" and re.search(
                    r"/play/(audio/|(frame|hud|main|module|raster|save|sdl|view|window)[.])",
                    path.as_posix()):
                continue
            sources.append(path)
    check(all((game/name).is_dir() for name in config.split(":")[1:]), "missing module")
    return sha256((config+"".join(map(digest, sources))).encode()).hexdigest()


def contract(build, profile="benchmark", bodies=64):
    config = dict(world=profile, profile=profile, seed=1, bodies=bodies, build=build,
                  enable_npc=True, dock_enabled=False)
    return dict(network_version="1.0", physics_profile="island.si.v1", tick_rate=60,
                action_digest=sha256(b"move,look,jump,interact,ui,ability,drive,steer,brake:v1").hexdigest(),
                schema_digest=sha256(b"network.visible.1").hexdigest(),
                simulation_digest=sha256(json.dumps(config, sort_keys=True,
                                         separators=(",", ":")).encode()).hexdigest())


def assess_sample(sample, count):
    summary = summarize(sample, count)
    check("workers" in summary and summary["workers"]["counter_unit"] == "thread_cycles", "worker data")
    for name, values in {"combined": sample["samples"]["combined_ms"],
                         **sample["samples"]["instances_ms"]}.items():
        stats = summary["metrics"][name]
        stats["longest_late_streak"] = max((sum(1 for _ in group) for late, group in
            groupby(values, key=lambda t: t > 1000/60) if late), default=0)
        stats["max_lag_ms"] = max(0, max(values)-1000/60)
        raw = sample["combined"] if name == "combined" else sample["instances"][name]
        stats["snapshot_bytes_per_sim_second"] = raw["queued_bytes"] * 60/count
    return summary


def assess_round(folder, number, binaries, handshake):
    path = folder/f"round-{number}.json"
    data = json.loads(path.read_bytes())
    load, clients = data["load"], data["clients"]
    check(data["case"] == "M15-A06" and not data["timed_out"] and not data["qualifies_as_S1"], "case")
    check(all(data[k] == v for k, v in binaries.items()), "binary mismatch")
    check(load["cycle"] == load["world_tick"] == load["target_ticks"] == data["target_ticks"] == 9000
          and load["first_step_checked"] and load["complete"] and not load["error"]
          and load["watchers"] == 16 and len(load["rounds"]) == 1, "workload")
    check(data["tick_rate"] == 60 and data["replication_interval"] == 3 and
          data["warmup_ticks_per_round"] == 1800 and data["measured_ticks_per_round"] == 7200,
          "schedule")
    epoch = load["authority_epoch"]
    check(len(data["initial"]) == 2 and {x["instance_id"] for x in data["initial"]} ==
          {"island-a", "island-b"} and all(x["ready"] and x["tick"] == 0 and x["world_id"] == "benchmark"
          and x["handshake"] == handshake and x["authority_epoch"] == epoch for x in data["initial"]),
          "initial world or handshake")
    inputs = input_summary(data)
    check(inputs["verified_client_inputs"] and clients["passed"] and clients["accounted"], "input accounting")
    check(all(p["complete"] and p["last_tick"] == 9000 and p["frames"] + p["skipped"] == 3000
              for p in clients["clients"]), "client coverage")
    warm = assess_sample(load["warmup"], 1800)
    measured = assess_sample(load["rounds"][0], 7200)
    check(warm["packets"] + measured["packets"] == clients["frames"] + clients["skipped"] == 48000
          and warm["coalesced"] + measured["coalesced"] == clients["skipped"], "packets")
    check(clients["skipped"] or warm["bytes"] + measured["bytes"] == clients["down_bytes"], "bytes")
    priority = load["tick_priority"]
    check(priority["enabled"] and len(priority["slots"]) == 4, "priority unavailable")
    for slot, row in enumerate(priority["slots"]):
        check(row["skipped"] == row["failed"] == 0, "priority change failed")
        if slot:
            check(row["raised"] == row["restored"] == 9000, "worker restoration")
        else:
            check(row["raised"] >= 9000 and 0 <= row["raised"]-row["restored"] <= 1, "ticker restoration")
    observer = folder/f"obs-{number}"
    env = json.loads((observer/"observer.json").read_bytes())
    events = [json.loads(line) for line in (observer/"samples.jsonl").read_bytes().splitlines()]
    check(len(events) == env["samples"] and env["exit_code"] == 0 and events and
          sum(bool(e["builders"]) for e in events) == env["samples_with_builders"], "observer")
    return dict(round=number, authority_epoch=epoch, timer=load["timer"], host=env, inputs=inputs,
                reports={p.relative_to(folder).as_posix():digest(p)
                         for p in (path, observer/"observer.json", observer/"samples.jsonl")},
                priority=priority, peak_process_bytes=load["peak_process_bytes"],
                host_cpu_median_pct=median(e["cpu_pct"] for e in events),
                received=clients["frames"], skipped=clients["skipped"], down_bytes=clients["down_bytes"],
                input_bytes_per_sim_second=inputs["up_bytes"]/150,
                warmup=warm, measured=measured)


def package_identity(folder, binaries, build):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from b3d.m20_archive import verify
    source = folder/"packages/index.json"
    index = json.loads(source.read_bytes())
    check(index["external_distribution"] is False, "expected local candidate")
    # The shipped island lock and the stress route bind the same build
    # to different simulations. Recompute all six fields for both.
    check(index["compatibility"]["network"] == contract(build, "island", 0), "network compatibility")
    archives = {}
    for role, product in (("server", "server"), ("client", "player")):
        exe = f"b3d-{role}.exe"
        package, = (row for row in index["packages"]
                    if row["product"] == product and row["platform"] == "windows-x64")
        name = f"b3d-{product}-windows-x64.zip"
        check(package["filename"] == name, "unexpected package filename")
        manifest = verify(source.parent/name, package)
        row, = (f for f in manifest["files"] if f["path"] == exe)
        check(row["sha256"] == binaries[role+"_sha256"] ==
              digest(folder/"離線 測試/windows-x64"/product/exe), "extracted binary")
        archives[name] = package["artifact_id"]
    return dict(release_id=index["release_id"], index_sha256=digest(source), archives=archives)


def assess(base, release=None):
    game, build = base/"game", base/"build"
    net = fingerprint(game)
    check(net in (build/"build.ninja").read_text(encoding="utf8"), "sources differ from build")
    binaries = {name+"_sha256":digest(build/f"b3d-{name}.exe") for name in ("client", "server")}
    handshake = contract(net)
    candidate = package_identity(release, binaries, net) if release else None
    results = [assess_round(base/"long", i, binaries, handshake) for i in (1, 2, 3)]
    check(len({r["authority_epoch"] for r in results}) == 3, "epochs reused")
    for left, right in zip(results, results[1:]):
        check(datetime.fromisoformat(left["host"]["finished"]) <
              datetime.fromisoformat(right["host"]["started"]), "overlapping processes")
    return dict(scope="Windows x64 local TCP, fresh authority each round, no persistence",
                qualifies_as_S1=False, build=net, handshake=handshake, package=candidate,
                **binaries, rounds=results,
                all_local_limits_met=all(r["measured"]["within_p99_budget"] and not r["skipped"]
                                         and not r["host"]["samples_with_builders"] for r in results))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("--release", type=Path, help="核對本機交付索引、雙包和解壓後的實際程式")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = assess(args.base.resolve(), args.release)
    if args.output.exists():
        check(json.loads(args.output.read_bytes()) == report, "summary mismatch")
    else:
        with args.output.open("x", encoding="utf8", newline="\n") as out:
            json.dump(report, out, indent=2, allow_nan=False)
            out.write("\n")
    for item in report["rounds"]:
        print(item["round"], item["measured"]["metrics"]["combined"])
    print("Local timing only", report["all_local_limits_met"])
