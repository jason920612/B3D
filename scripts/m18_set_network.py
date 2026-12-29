"""M18 三入口各自啟動一個短期本機遊戲伺服器，末尾明確排空。"""
import json
import shutil
from pathlib import Path
import subprocess
import sys
import time

INSTANCE = "m18-loopback"


def build(ctx):
    server = ctx.root / ".runtime/game/build/b3d-server.exe"
    if not server.is_file():
        source = ctx.repo / ".runtime/m20/breakwater/離線 測試/windows-x64/server/b3d-server.exe"
        shutil.copy2(source, server)
    target = [INSTANCE]
    ctx.add("game.net.start", target, dict(listen="127.0.0.1:0", profile="island", seed=7,
                                          world_id=ctx.world, realtime=False))
    ctx.add("game.net.join", target, dict(role="player", player_id="alice", caller="alice"),
            key="alice", read=("game.net.inspect", target, dict(caller="alice",
                  connection_id="$result.items.0.connection_id", fields=["ready", "closed_seq"])))
    fields = dict(fields=["paused","realtime","connections","active_players","state"])
    ctx.add("game.net.step", target, dict(ticks=3), read=("game.net.inspect", target, fields))
    ctx.add("game.net.inspect", target, fields)
    ctx.add("game.net.stop", target, dict(drain_ticks=1))
    ctx.skip("game.net.leave", "另由 transfer 組使用當次加入取得的連線 ID。")
    for op in ("watch", "benchmark"):
        ctx.skip("game.net."+op, "另由獨立的 16 名訂閱者測試組驗證。")
    ctx.skip("game.net.transfer", "另由 transfer 組驗證兩個實例的移交。")
    ctx.skip("game.net.stream", "另由 stream 組驗證一般海島的逐步推送與獨立讀回。")


def compare(case, result, reading):
    op = case["operation"]
    item, other = result["items"][0], reading["items"][0]
    assert result["endpoint"].startswith("127.0.0.1:") and result["endpoint"] == reading["endpoint"]
    assert result["authority_epoch"] == reading["authority_epoch"] == item["authority_epoch"] == other["authority_epoch"]
    fields = ["instance_id", "world_id", "tick"]
    if op == "game.net.start":
        assert item["ready"] and not result["shutdown"] and item["tick"] == 0
        fields += ["ready", "handshake"]
    elif op == "game.net.join":
        assert item["player_id"] == "alice" and item["ready"] and item["role"] == "player"
        fields += ["ready", "closed_seq"]
    elif op == "game.net.step":
        assert item["tick"] == 3 and not item["paused"]
        assert other["connections"] == other["active_players"] == 1 and "alice" in other["state"]["players"]
        fields += ["paused"]
    elif op == "game.net.inspect":
        assert item["tick"] == 3 and not item["realtime"]
        fields += case["parameters"]["fields"]
    elif op == "game.net.stop":
        # 回復點含當次伺服器的 authority_epoch，完整值已與同副本的 task.get 核對。
        assert result["shutdown"] and not item["draining"] and len(item["checkpoint"]) == 64
        fields += ["draining"]
    else:
        raise ValueError(op)
    return {k:item[k] for k in fields}, {k:other[k] for k in fields}


def _record(workspace):
    private = Path(__file__).resolve().parents[1] / ".runtime/m18"
    if (not workspace.is_relative_to(private) or workspace.name not in ("cli","standalone","blender")
            or not (workspace.parent/"kit").is_dir()):
        raise ValueError("僅限 M18 的新測試副本")
    cases = json.loads((workspace.parent/"cases.json").read_text(encoding="utf8"))
    if ([case["operation"] for case in cases] != ["game.net."+op for op in ("start","join","step","inspect","stop")]
            or any(case["targets"] != [INSTANCE] for case in cases)
            or cases[0]["parameters"]["listen"] != "127.0.0.1:0"):
        raise ValueError("僅接受隔離的本機伺服器測例")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from b3d.game import data_root
    return data_root(workspace, "main") / "network/endpoint.json"


def guard(workspace):
    """由外層驅動器在第一個動作前啟動，避免 GUI 失敗時遺留伺服器。"""
    workspace = Path(workspace).resolve(strict=True)
    record = _record(workspace)
    if record.exists():
        raise FileExistsError(record)
    log = workspace.parent / (workspace.name + "-guard.log")
    with log.open("xb") as stream:
        return subprocess.Popen([sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()),
                                 str(workspace)],
                                stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))


def _watch(workspace):
    from m18_matrix import call, result
    path = _record(workspace)
    end = time.monotonic()+360
    while not path.exists():
        if time.monotonic() > end:
            return
        time.sleep(.1)
    try:
        info = json.loads(path.read_text(encoding="utf8"))
    except FileNotFoundError:
        return
    if not info["endpoint"].startswith("127.0.0.1:") or not info["launch_id"]:
        raise ValueError("非測試啟動的本機伺服器")
    end = time.monotonic()+90
    while time.monotonic() < end:
        if not path.exists():
            return
        time.sleep(.2)
    try:
        current = json.loads(path.read_text(encoding="utf8"))
    except FileNotFoundError:
        return
    if current == info:
        # 不依 PID 終止程序。服務端再核對即時端點和權威世代，避免重啟後誤停。
        packet = call(workspace, "game.net.stop", [INSTANCE],
                      dict(endpoint=info["endpoint"],authority_epoch=info["authority_epoch"],drain_ticks=1),
                      persistent=True)
        if not result(packet)["shutdown"]:
            raise RuntimeError("伺服器未排空")
        print("已關閉逾時的測試實例")


if __name__ == "__main__":
    _watch(Path(sys.argv[1]).resolve(strict=True))
