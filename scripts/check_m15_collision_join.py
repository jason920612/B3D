"""M15-A01 的本機部分。用兩份實際產生的物理世界交叉驗證 Inlet 的玩家交握。"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import m20_archive
from check_m15 import Server
from check_m20_headless import dependencies, loaded_modules

INDEX_PIN = "4d8dd0b131da7ffb86b80f88c31d071e2e8a20abc0b599306d6f98f1079b3d60"
NET_BUILD = "a4b61529d48884a8eaee942f27937f5b538a49e2860b64573f66011f6903a035"
PLATFORM = "windows-x64" if os.name == "nt" else "linux-x64"
WORLDS = {"island": 7, "alternate": 8}


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def install(folder, root, index):
    binaries, evidence = {}, {}
    for role, binary in (("player", "b3d-client"), ("server", "b3d-server")):
        name = binary + (".exe" if os.name == "nt" else "")
        row, = (r for r in index["packages"] if r["product"] == role and r["platform"] == PLATFORM)
        archive = folder / row["filename"]
        manifest = m20_archive.verify(archive, row)
        assert manifest["network"] == index["compatibility"]["network"]
        entry, = (f for f in manifest["files"] if f["path"] == name)
        path = root / name
        for member, _, stream, _ in m20_archive._members(archive, PLATFORM):
            if member == name:
                with path.open("xb") as target:
                    target.write(stream.read())
        assert sha256(path.read_bytes()).hexdigest() == entry["sha256"]
        path.chmod(0o700)
        binaries[role] = path
        evidence[name] = dict(archive_sha256=row["artifact_id"], executable_sha256=entry["sha256"])
    return binaries, evidence


def checkpoint(root):
    raw = (root / "network/checkpoint.json").read_bytes()
    record = json.loads(raw)
    payload = raw.partition(b',"state":')[2][:-1]
    assert json.loads(payload) == record["state"] and sha256(payload).hexdigest() == record["digest"]
    return record["state"]["worlds"], sha256(raw).hexdigest()


def geometry(worlds, contracts):
    # Reconstruct the authority's exact lock inputs from the persisted M9 bodies, not a supplied hash.
    configs, bodies = {}, {}
    for name, count in WORLDS.items():
        w = worlds[name]
        p = w["physics"]
        items = {b["entity_id"]: b for b in p["bodies"]}
        spheres = {k for k, b in items.items() if b["mode"] == "dynamic"}
        assert spheres == {f"buoy-{i}" for i in range(count)}
        assert len(items) == len(p["bodies"]) == count + 2 and set(items) - spheres == {"north", "south"}
        assert w["dynamic_bodies"] == len(spheres) and w["tick"] == p["tick"] == 0
        config = dict(world=w["world_id"], profile=w["profile"], seed=w["seed"], bodies=len(spheres),
                      build=NET_BUILD, enable_npc=w["enable_npc"], dock_enabled=w["dock_enabled"])
        assert contracts[name] == w["handshake"] and digest(config) == contracts[name]["simulation_digest"]
        configs[name], bodies[name] = config, items
    assert dict(configs["island"], bodies=8) == configs["alternate"]
    assert {k for k in contracts["island"] if contracts["island"][k] != contracts["alternate"][k]} == {
        "simulation_digest"}
    extra = bodies["alternate"]["buoy-7"]
    assert dict(bodies["island"], **{"buoy-7": extra}) == bodies["alternate"]
    assert extra["shape"] == {"kind": "sphere", "radius_m": 0.25}
    return dict(lock_inputs=configs, handshakes=contracts, added_body=extra,
                shared_bodies_sha256=digest(bodies["island"]), north=bodies["island"]["north"])


def join(client, name, world, contract):
    result = client.call("join", [world], caller=name, role="player", player_id=name, handshake=contract)
    packet = result["packet"]
    assert result["ready"] and result["handshake"] == contract and result["player_id"] == name
    assert result["baseline_tick"] == packet["tick"] == 0 and packet["baseline_id"] == packet["snapshot_id"]
    view = packet["snapshot"]
    assert view["instance_id"] == world and name in view["players"] and digest(view) == packet["visible_digest"]
    assert set(view["bodies"]) == {f"buoy-{i}" for i in range(WORLDS[world])}
    return result, dict(client_pid=client.records[-1]["client_pid"], tick=packet["tick"],
                        baseline_id=packet["baseline_id"], visible_digest=packet["visible_digest"],
                        bodies=sorted(view["bodies"]), players=sorted(view["players"]), ready=result["ready"])


def exercise(server, client, contracts):
    geometry_report = geometry(checkpoint(server.root)[0], contracts)
    sessions, baselines = {}, {}
    first_snapshot = None
    for name in ("alice", "bob"):
        result, baselines[name] = join(client, name, "island", contracts["island"])
        if first_snapshot is None:
            first_snapshot = result["packet"]["snapshot"]
        sessions[name] = dict(caller=name, connection_id=result["connection_id"], authority_epoch=result["authority_epoch"])
    assert sessions["alice"]["connection_id"] != sessions["bob"]["connection_id"]
    before, pin = checkpoint(server.root)
    principal = before["island"]
    assert set(principal["players"]) == set(principal["accounts"]) == set(sessions)
    assert principal["generation"] == len(principal["peers"]) == 2
    denied = client.call("join", role="player", caller="eve", player_id="eve", handshake=contracts["alternate"],
                         error="REVISION_CONFLICT")
    rejected = client.records[-1]
    assert denied == {"differences": {"simulation_digest": dict(expected=contracts["island"]["simulation_digest"],
                                                               received=contracts["alternate"]["simulation_digest"])}}
    after, second_pin = checkpoint(server.root)
    assert pin == second_pin and before == after
    state = server.call("inspect")
    assert state["active_players"] == state["connections"] == 2 and set(state["state"]["players"]) == set(sessions)
    rejection = dict(client_pid=rejected["client_pid"], error=rejected["response"]["error"]["code"],
                     differences=denied["differences"], checkpoint_before=pin, checkpoint_after=second_pin,
                     generation=principal["generation"], actors=sorted(principal["players"]),
                     accounts=sorted(principal["accounts"]), connections=state["connections"])
    # Same client, same contract. Only change the destination to the matching physics instance.
    _, baselines["eve"] = join(client, "eve", "alternate", contracts["alternate"])
    for name, session in sessions.items():
        ack = client.call("game.input.submit", **session, player_id=name, input_seq=1, target_tick=1,
                          actions=[dict(action="move", value=[0, 1])])
        assert ack["status"] == "queued"
    server.call("step", ticks=1)
    players = server.call("inspect")["state"]["players"]
    moves = {}
    for name, session in sessions.items():
        view = client.call("inspect", **session)
        verdict = view["verdicts"]["1"]
        assert view["ready"] and view["closed_seq"] == verdict["resolved_tick"] == 1 and verdict["status"] == "applied"
        start = state["state"]["players"][name]["position_m"]
        end = players[name]["position_m"]
        assert start[:2] != end[:2]
        moves[name] = dict(start_m=start, end_m=end, status=verdict["status"], tick=verdict["resolved_tick"])
    server.call("step", ["alternate"], ticks=154)
    approaching = server.call("inspect", ["alternate"])["state"]["bodies"]["buoy-7"]
    server.call("step", ["alternate"], ticks=1)
    worlds, _ = checkpoint(server.root)
    assert worlds["island"]["tick"] == 1 and worlds["alternate"]["tick"] == 155
    physics = worlds["alternate"]["physics"]
    contact, = (e for e in physics["events"] if e["kind"] == "contact.begin" and e["pair"] == ["buoy-7", "north"])
    reflected, = (b for b in physics["bodies"] if b["entity_id"] == "buoy-7")
    assert contact["tick"] == 155 and contact["normal_impulse_ns"] > 0
    assert approaching["velocity_mps"][1] > 0 > reflected["velocity_mps"][1]
    evidence = dict(before_velocity_mps=approaching["velocity_mps"], after_velocity_mps=reflected["velocity_mps"],
                    event=contact)
    return dict(geometry=geometry_report, baselines=baselines, first_snapshot=first_snapshot,
                rejection=rejection, moves=moves, collision=evidence,
                authority_pid=server.pid, loaded_modules=loaded_modules(server.pid))


def run(folder):
    raw = (folder / "index.json").read_bytes()
    assert sha256(raw).hexdigest() == INDEX_PIN
    index = json.loads(raw)
    with TemporaryDirectory(prefix="b3d-join-") as tmp:
        root = Path(tmp)
        files, receipts = install(folder, root, index)
        imports = dependencies(files["server"])
        server, client = Server(files["server"], root), Server(files["player"], root)
        contracts = {}
        try:
            for name, count in WORLDS.items():
                start = server.call("start", [name], listen="127.0.0.1:0", world_id="island", profile="island",
                                    seed=1, dynamic_bodies=count)
                contracts[name] = start["handshake"]
            result = exercise(server, client, contracts)
        finally:
            if contracts:
                server.call("stop", list(contracts))
        for path in files.values():
            assert sha256(path.read_bytes()).hexdigest() == receipts[path.name]["executable_sha256"]
        return dict(result, platform=PLATFORM, imports=imports, binaries=receipts, release_id=index["release_id"],
                    index_sha256=INDEX_PIN, transport="tcp.loopback", independent_host=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--also-wsl", action="store_true", help="另以同機 WSL Ubuntu 執行 Linux 原包")
    parser.add_argument("--output", type=Path, help="另存新 JSON，預設寫到 stdout")
    args = parser.parse_args()
    if not __debug__ or (args.also_wsl and os.name != "nt") or (args.output and args.output.exists()):
        parser.error("需要啟用 Python 斷言、未使用的輸出檔名，且僅 Windows 可選 --also-wsl")
    local = run(ROOT / "dist/B3D-M20-preview-c2404663")
    reports = {PLATFORM: local}
    if args.also_wsl:
        other = json.loads(subprocess.check_output(
            ["wsl.exe", "-d", "Ubuntu", "--", "python3", "-B", "scripts/check_m15_collision_join.py"],
            cwd=ROOT, timeout=120))["linux-x64"]
        assert all(local[key] == other[key] for key in
                   ("release_id", "index_sha256", "geometry", "first_snapshot", "moves", "collision"))
        reports["linux-x64"] = other
    output = json.dumps(reports, indent=2, sort_keys=True)
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(output + "\n")
    else:
        print(output)
