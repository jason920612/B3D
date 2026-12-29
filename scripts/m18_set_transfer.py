"""用真實加入取得的連線結清離線玩家，再將角色交到同一伺服器的第二個實例。"""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

SOURCE, DESTINATION = "m18-origin", "m18-destination"
TARGETS = [SOURCE, DESTINATION]


def build(ctx):
    server = ctx.root / ".runtime/game/build/b3d-server.exe"
    if not server.is_file():
        source = ctx.repo / ".runtime/m20/breakwater/離線 測試/windows-x64/server/b3d-server.exe"
        shutil.copy2(source, server)
    ctx.add("game.net.leave", [SOURCE], dict(caller="alice",
            connection_id="$setup.alice.items.0.connection_id"),
            read=("game.net.inspect", [SOURCE], dict(fields=["state","connections"])))
    ctx.add("game.net.transfer", [SOURCE], dict(player_id="alice", phase="commit",
            destination_instance_id=DESTINATION), read=("game.net.inspect", TARGETS,
            dict(transfer_id="$result.items.0.transfer_id", fields=["state","transfer","connections"])))
    ctx.add("game.net.stop", TARGETS, dict(drain_ticks=1))


def _record(workspace):
    repo = Path(__file__).resolve().parents[1]
    if (not workspace.is_relative_to(repo/".runtime/m18")
            or workspace.name not in ("cli","standalone","blender")
            or not (workspace.parent/"kit").is_dir()):
        raise ValueError("只接受隔離測試副本")
    cases = json.loads((workspace.parent/"cases.json").read_text(encoding="utf8"))
    if [(c["operation"],c["targets"]) for c in cases] != [
            ("game.net.leave",[SOURCE]), ("game.net.transfer",[SOURCE]), ("game.net.stop",TARGETS)]:
        raise ValueError("非指定的跨實例移交案例")
    sys.path.insert(0,str(repo))
    from b3d.game import data_root
    return data_root(workspace, "main")/"network/endpoint.json"


def _drain(workspace, endpoint, epoch):
    from m18_matrix import call, result
    packet = call(workspace,"game.net.stop",TARGETS,
                  dict(drain_ticks=1, endpoint=endpoint, authority_epoch=epoch), persistent=True)
    if not result(packet)["shutdown"]:
        raise RuntimeError("伺服器未排空")


def _watch(workspace):
    path = _record(workspace)
    limit = time.monotonic()+90
    while not path.exists():
        if time.monotonic() >= limit:
            return
        time.sleep(.1)
    try:
        info = json.loads(path.read_text(encoding="utf8"))
        if not info["launch_id"] or not info["endpoint"].startswith("127.0.0.1:"):
            return
        deadline = time.monotonic()+90
        while time.monotonic() < deadline:
            if not path.exists():
                return
            time.sleep(.25)
        if json.loads(path.read_text(encoding="utf8")) != info:
            return
    except FileNotFoundError:
        return
    _drain(workspace,info["endpoint"],info["authority_epoch"])


def prepare(workspace: Path) -> dict:
    from m18_matrix import call, result
    workspace = workspace.resolve(strict=True)
    record = _record(workspace)
    if record.exists():
        raise FileExistsError(record)
    with (workspace.parent/(workspace.name+"-transfer-guard.log")).open("xb") as stream:
        subprocess.Popen([sys.executable,"-B","-X","utf8",str(Path(__file__).resolve()),str(workspace)],
                         stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                         creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    start = call(workspace,"game.net.start",TARGETS,
                 dict(listen="127.0.0.1:0", profile="island", seed=7, realtime=False), persistent=True)
    server = result(start)
    try:
        assert server["endpoint"].startswith("127.0.0.1:") and len(server["items"]) == 2
        assert all(item["ready"] for item in server["items"])
        joined = call(workspace,"game.net.join",[SOURCE],dict(caller="alice",role="player",player_id="alice"))
        assert result(joined)["authority_epoch"] == server["authority_epoch"]
        assert result(joined)["items"][0]["ready"]
        return {"alice":joined}
    except Exception:
        _drain(workspace,server["endpoint"],server["authority_epoch"])
        raise


def compare(case, result, reading):
    assert result["endpoint"].startswith("127.0.0.1:") and result["endpoint"] == reading["endpoint"]
    epoch = result["authority_epoch"]
    assert epoch == reading["authority_epoch"] and all(
        item["authority_epoch"] == epoch for item in result["items"] + reading["items"])
    item, after = result["items"][0], reading["items"][0]
    if case["operation"] == "game.net.leave":
        assert item["closed_seq"] == 0 and after["connections"] == 0
        assert "alice" in after["state"]["players"]
        fields = ("instance_id","world_id","tick")
        return {k:item[k] for k in fields}, {k:after[k] for k in fields}
    if case["operation"] == "game.net.transfer":
        source, dest = reading["items"]
        assert [source["instance_id"],dest["instance_id"]] == TARGETS
        assert "alice" not in source["state"]["players"] and "alice" in dest["state"]["players"]
        assert item["status"] == "committed" and item["player_id"] == "alice"
        assert [item["source"],item["destination"]] == TARGETS
        transfer = source["transfer"]
        assert transfer == dest["transfer"] and transfer["transfer_id"] == item["transfer_id"]
        assert all(item[key] == value for key,value in transfer.items())
        # 移交 ID 取自各入口的獨立冪等鍵。先核對兩端的完整記錄，再作跨副本比對。
        keys = ("source","destination","player_id","status","source_tick","destination_tick",
                "activation_tick","key","mapping")
        return {k:item[k] for k in keys}, {k:transfer[k] for k in keys}
    assert case["operation"] == "game.net.stop" and result["shutdown"] and reading["shutdown"]
    assert [i["instance_id"] for i in result["items"]] == TARGETS
    assert all(not i["draining"] and len(i["checkpoint"]) == 64 for i in result["items"])
    return tuple([[i["instance_id"],i["tick"],i["draining"]] for i in data["items"]]
                 for data in (result,reading))


if __name__ == "__main__":
    _watch(Path(sys.argv[1]).resolve(strict=True))
