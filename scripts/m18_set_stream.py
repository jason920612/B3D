"""三個入口各自加入一般海島，收到逐步推送後再由獨立 CLI 讀回可見狀態。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Event
import time

from check_m15 import Server
from m18_matrix import call, load, result, write

TARGET = ["m18-stream"]
TICKS = 3


def build(ctx):
    if not (ctx.root / ".runtime/game/build/b3d-server.exe").is_file():
        raise ValueError("請以 --host 提供含同版 b3d-game.exe 和 b3d-server.exe 的建置目錄")
    ctx.add("game.net.stream", TARGET, dict(
        caller="alice", ticks=TICKS, connection_id="$setup.alice.items.0.connection_id",
        authority_epoch="$setup.alice.authority_epoch"),
        read=("game.net.inspect", TARGET, dict(
            caller="alice", connection_id="$result.items.0.connection_id",
            authority_epoch="$result.authority_epoch", resync=True)))


def _advance(owner, peer, closed):
    deadline = time.monotonic() + 90
    while not closed.wait(.1) and time.monotonic() < deadline:
        if owner.call("inspect", TARGET, **peer, fields=["streaming"])["streaming"]:
            for tick in range(1, TICKS + 1):
                state = owner.call("step", TARGET, authority_epoch=peer["authority_epoch"], ticks=1)
                if state["tick"] != tick:
                    raise ValueError("海島未按指定步數前進")
            return
    raise TimeoutError("未建立一般海島的即時訂閱")


@contextmanager
def session(workspace):
    from b3d.game import data_root
    workspace = workspace.resolve(strict=True)
    case, = load(workspace.parent / "cases.json")
    if (workspace.parent.parent != Path(__file__).resolve().parents[1] / ".runtime/m18"
            or workspace.name not in ("cli", "standalone", "blender")
            or case["operation"] != "game.net.stream" or case["targets"] != TARGET
            or case["parameters"]["ticks"] != TICKS):
        raise ValueError("僅接受隔離海島的三步訂閱")
    data = data_root(workspace, "main")
    record = data / "network/endpoint.json"
    if data.resolve() != data or record.exists():
        raise ValueError("需使用尚未啟動專服的新副本")
    owner = Server(workspace.parent / "kit/.runtime/game/build/b3d-server.exe", data)
    started = result(call(workspace, "game.net.start", TARGET, dict(
        listen="127.0.0.1:0", profile="island", seed=7, realtime=False), persistent=True))
    epoch = started["authority_epoch"]
    try:
        joined = call(workspace, "game.net.join", TARGET, dict(caller="alice", player_id="alice", role="player"))
        row, = result(joined)["items"]
        if row["authority_epoch"] != epoch or not row["ready"] or row["tick"] != 0:
            raise ValueError("海島基準同步失敗")
        peer = dict(caller="alice", connection_id=row["connection_id"], authority_epoch=epoch)
        closed = Event()
        with ThreadPoolExecutor(1) as pool:
            advance = pool.submit(_advance, owner, peer, closed)
            try:
                yield {"alice": joined}
            finally:
                closed.set()
                advance.result()
    finally:
        info = load(record)
        if (info["endpoint"] != started["endpoint"] or not info["endpoint"].startswith("127.0.0.1:")
                or info["authority_epoch"] != epoch):
            raise ValueError("測試端點已更換")
        stop = result(call(workspace, "game.net.stop", TARGET, dict(
            endpoint=info["endpoint"], authority_epoch=epoch, drain_ticks=1), persistent=True))
        if not stop["shutdown"] or record.exists():
            raise RuntimeError("測試專服未排空")
        write(workspace / "stream-steps.json", {"calls": owner.records, "shutdown": stop})


def compare(case, response, reading):
    stream, = response["items"]
    observed, = reading["items"]
    params = case["parameters"]
    assert response["endpoint"] == reading["endpoint"] and response["endpoint"].startswith("127.0.0.1:")
    assert response["authority_epoch"] == reading["authority_epoch"] == params["authority_epoch"]
    assert stream["authority_epoch"] == observed["authority_epoch"] == params["authority_epoch"]
    assert stream["instance_id"] == observed["instance_id"] == TARGET[0]
    assert stream["connection_id"] == params["connection_id"] and stream["player_id"] == params["caller"]
    assert stream["tick"] == 0 and stream["last_tick"] == observed["tick"] == stream["frames"] == TICKS
    assert stream["lost"] == stream["reordered"] == 0
    assert stream["subscribed"] and stream["role"] == "player" and observed["ready"]
    assert stream["view"] == observed["packet"]["snapshot"]
    samples = stream["samples"]
    assert [s["tick"] for s in samples] == list(range(1, TICKS + 1))
    assert all(s["applied_tick"] == s["tick"] and s["applied_digest"] == s["server_digest"] for s in samples)
    return (dict(instance=stream["instance_id"], tick=stream["last_tick"], digest=samples[-1]["applied_digest"]),
            dict(instance=observed["instance_id"], tick=observed["tick"], digest=observed["packet"]["visible_digest"]))
