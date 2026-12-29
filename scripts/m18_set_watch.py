"""兩種短期回環串流。每個入口實際扮演首位玩家，其餘 15 位由原生客戶端補足。"""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
from uuid import uuid4

from m18_matrix import call, load, result, write

INSTANCES = ["m18-watch-a", "m18-watch-b"]
TICKS = 6
ROSTER = {(world, f"p{i}") for world in INSTANCES for i in range(8)}


def build(ctx):
    server = ctx.root / ".runtime/game/build/b3d-server.exe"
    if not server.exists():
        shutil.copy2(ctx.repo / ".runtime/m20/breakwater/離線 測試/windows-x64/server/b3d-server.exe", server)
    ctx.add("game.net." + ctx.group, INSTANCES[:1],
            dict(player_id="p0", caller="p0", connection_id="$setup.alice.items.0.connection_id", ticks=TICKS),
            read=("game.net.inspect", INSTANCES, dict(fields=["load", "active_players", "connections"])))


def _paths(workspace):
    base = Path(__file__).resolve().parents[1] / ".runtime/m18"
    workspace = Path(workspace).resolve(strict=True)
    if not workspace.is_relative_to(base) or workspace.name not in ("cli", "standalone", "blender"):
        raise ValueError("只允許 M18 私人測試副本")
    case, = load(workspace.parent / "cases.json")
    if (case["operation"] not in ("game.net.watch", "game.net.benchmark")
            or case["targets"] != INSTANCES[:1] or case["parameters"]["ticks"] != TICKS):
        raise ValueError("測試只接受六步訂閱")
    data = workspace / ".b3d/game" / sha256(b"main").hexdigest()
    if data.resolve() != data:
        raise ValueError("不可重新指向遊戲資料")
    return workspace / "watch-test", data, case["operation"]


def _client(exe, data, op, peer):
    params = dict(player_id=peer["player_id"], caller=peer["player_id"], ticks=TICKS,
                  connection_id=peer["connection_id"])
    req = dict(protocol="1.0", request_id=uuid4().hex, operation=op,
               targets=[peer["instance_id"]], parameters=params)
    run = subprocess.run([exe, "--root", data, "--request"], input=json.dumps(req).encode()+b"\n",
                         capture_output=True, timeout=75, creationflags=subprocess.CREATE_NO_WINDOW)
    reply = json.loads(run.stdout)
    if run.returncode or not reply["success"] or reply["request_id"] != req["request_id"]:
        raise ValueError(reply.get("error", "原生訂閱回覆不符"))
    row, = reply["result"]["items"]
    if (row["last_tick"] != TICKS or row["frames"] < 1 or row["frames"] + row["skipped"] != TICKS // 3
            or row["player_id"] != peer["player_id"] or row["instance_id"] != peer["instance_id"]):
        raise ValueError("原生客戶端未收到最終快照")
    return row


def _run(workspace):
    folder, data, op = _paths(workspace)
    record = data / "network/endpoint.json"
    if record.exists():
        raise FileExistsError(record)
    exe = workspace.parent / "kit/.runtime/game/build/b3d-server.exe"
    started = result(call(workspace, "game.net.start", INSTANCES,
                          dict(listen="127.0.0.1:0", profile="benchmark", realtime=False, seed=1,
                               capacity=8, dynamic_bodies=64), persistent=True))
    try:
        peers = []
        for i in range(8):
            player = f"p{i}"
            for targets in ([INSTANCES[:1], INSTANCES[1:]] if not i else [INSTANCES]):
                packet = call(workspace, "game.net.join", targets,
                              dict(role="player", caller=player, player_id=player))
                if i == 0 and targets == INSTANCES[:1]:
                    primary = packet
                peers.extend(result(packet)["items"])
        if {(r["instance_id"], r["player_id"]) for r in peers if r["ready"]} != ROSTER:
            raise ValueError("未完成兩組各八名玩家的基準同步")
        with ThreadPoolExecutor(max_workers=15) as pool:
            jobs = [pool.submit(_client, exe, data, op, peer) for peer in peers[1:]]
            write(folder / "setup.json", {"alice": primary})
            (folder / "ready").touch()
            write(folder / "peers.json", [job.result() for job in jobs])
            deadline = time.monotonic() + 60
            while not (folder / "release").exists():
                if time.monotonic() > deadline:
                    raise TimeoutError("等待獨立重讀逾時")
                time.sleep(.1)
    finally:
        info = load(record)
        if (not info["endpoint"].startswith("127.0.0.1:") or info["endpoint"] != started["endpoint"]
                or info["authority_epoch"] != started["authority_epoch"]):
            raise RuntimeError("測試端點已更換")
        stop = result(call(workspace, "game.net.stop", INSTANCES,
                           dict(endpoint=info["endpoint"], authority_epoch=info["authority_epoch"], drain_ticks=1),
                           persistent=True))
        if not stop["shutdown"]:
            raise RuntimeError("測試伺服器仍在執行")
        write(folder / "shutdown.json", stop)


def prepare(workspace):
    folder, _, _ = _paths(workspace)
    folder.mkdir()
    with (folder / "run.log").open("xb") as log:
        child = subprocess.Popen([sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), str(workspace)],
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
    deadline = time.monotonic() + 120
    while not (folder / "ready").exists():
        if child.poll() is not None or time.monotonic() > deadline:
            raise RuntimeError(f"串流未就緒，請檢查 {folder / 'run.log'}")
        time.sleep(.1)
    return load(folder / "setup.json")


def cleanup(workspace):
    folder, _, _ = _paths(workspace)
    (folder / "release").touch()
    deadline = time.monotonic() + 90
    while not (folder / "finished").exists():
        if time.monotonic() > deadline:
            raise TimeoutError(f"串流未停止，請檢查 {folder / 'run.log'}")
        time.sleep(.1)
    if not load(folder / "shutdown.json")["shutdown"] or len(load(folder / "peers.json")) != 15:
        raise RuntimeError("訂閱或排空不完整")


def compare(case, result, reading):
    item, = result["items"]
    first, second = reading["items"]
    assert result["endpoint"] == reading["endpoint"] and result["endpoint"].startswith("127.0.0.1:")
    assert result["authority_epoch"] == item["authority_epoch"] == reading["authority_epoch"]
    assert item["subscribed"] and item["player_id"] == "p0" and item["last_tick"] == TICKS
    assert item["frames"] > 0 and item["frames"] + item["skipped"] == TICKS // 3
    assert item["baseline_id"] and item["down_bytes"] > 0
    for world, row in zip(INSTANCES, (first, second)):
        assert row["authority_epoch"] == item["authority_epoch"] and row["instance_id"] == world
        assert row["active_players"] == row["connections"] == 8
        load = row["load"]
        assert load["complete"] and not load["error"] and load["watchers"] == 16
        assert row["tick"] == load["cycle"] == load["world_tick"] == load["target_ticks"] == TICKS
        assert load["warmup"]["combined"]["packets"] == 16 * TICKS // 3
    expected = dict(instance=item["instance_id"], tick=item["last_tick"], frames=item["frames"] + item["skipped"])
    observed = dict(instance=first["instance_id"], tick=first["tick"], frames=first["load"]["cycle"] // 3)
    inputs = first["load"]["inputs"]
    if case["operation"] == "game.net.benchmark":
        assert {(r["instance_id"], r["player_id"]) for r in inputs if r["consumed"] == TICKS} == ROSTER
        peer, = [r for r in inputs if r["instance_id"] == INSTANCES[0] and r["player_id"] == "p0"]
        expected["inputs"], observed["inputs"] = item["inputs"], peer["inputs"]
    else:
        assert not inputs and "inputs" not in item
    return expected, observed


if __name__ == "__main__":
    workspace = Path(sys.argv[1])
    folder, _, _ = _paths(workspace)
    try:
        _run(workspace)
    finally:
        (folder / "finished").touch()
