"""原封編輯器透過同版獨立伺服器做短期、僅限回環的玩家移交。"""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

from m18_set_transfer import SOURCE, TARGETS

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / ".runtime/m18"
HIDDEN = getattr(subprocess,"CREATE_NO_WINDOW",0)
_ACTIVE = {}


def _paths(workspace, server_exe):
    workspace = Path(workspace).resolve(strict=True)
    out = workspace.parent
    server = Path(server_exe).resolve(strict=True)
    if (out.parent != PRIVATE or not (out.name.startswith("hl") or out.name=="harbor-net-dev")
            or workspace.name not in ("cli","standalone","blender")
            or server != out/"server/b3d-server.exe" or not server.is_file()):
        raise ValueError("只接受 M18 原封伺服器測試副本")
    python = out/"kit/python/python.exe"
    if (python.resolve(strict=True) != python
            or Path(os.environ["B3D_M18_PYTHON"]).resolve(strict=True) != python):
        raise ValueError("必須使用同批編輯器的 Python")
    if str(out/"kit") not in sys.path:
        sys.path.insert(0,str(out/"kit"))
    from b3d.game import data_root
    data = data_root(workspace, "main")
    path = data/"network/endpoint.json"
    if path.resolve() != path or not path.is_relative_to(workspace):
        raise ValueError("測試服務資料不得改指其他位置")
    return workspace, server, data, path


def _server(server, data, operation, params):
    packet = dict(protocol="1.0", request_id=uuid4().hex, operation=operation,
                  parameters=params, targets=TARGETS)
    proc = subprocess.run([server,"--root",data,"--request"], cwd=data.parent.parent.parent,
                          input=json.dumps(packet).encode()+b"\n", capture_output=True,
                          creationflags=HIDDEN, timeout=35)
    reply = json.loads(proc.stdout)
    if proc.returncode or not reply.get("success") or reply["request_id"] != packet["request_id"]:
        raise RuntimeError(reply.get("error","伺服器回應不符"))
    return reply["result"]


def _identity(path):
    raw = json.loads(path.read_text(encoding="utf8"))
    if not raw["endpoint"].startswith("127.0.0.1:") or not raw["launch_id"]:
        raise ValueError("非測試啟動的本機伺服器")
    return {k:raw[k] for k in ("launch_id","authority_epoch","endpoint","pid")}


def _drain(server,data,path,digest,identity):
    try:
        current = _identity(path)
    except FileNotFoundError:
        return
    if current != identity or digest != sha256(server.read_bytes()).hexdigest():
        raise RuntimeError("伺服器已變更，不可排空其他程序")
    stopped = _server(server,data,"game.net.stop",dict(
        drain_ticks=1, authority_epoch=identity["authority_epoch"], endpoint=identity["endpoint"]))
    if not stopped["shutdown"] or stopped["authority_epoch"] != identity["authority_epoch"]:
        raise RuntimeError("測試實例未排空")


def _watch(workspace,server_exe,digest):
    _,server,data,path = _paths(workspace,server_exe)
    end = time.monotonic()+50
    while not path.exists():
        if time.monotonic() >= end:
            return
        time.sleep(.2)
    try:
        identity = _identity(path)
    except FileNotFoundError:
        return
    end = time.monotonic()+180
    while time.monotonic() < end:
        if not path.exists():
            return
        time.sleep(.25)
    _drain(server,data,path,digest,identity)


def prepare(workspace: Path, server_exe: Path) -> dict:
    from m18_matrix import call, result
    workspace, server, data, path = _paths(workspace,server_exe)
    if path.parent.exists() or workspace in _ACTIVE:
        raise FileExistsError("只能在全新的測試副本啟動伺服器")
    digest = sha256(server.read_bytes()).hexdigest()
    out = workspace.parent
    with (out/(workspace.name+"-harbor-guard.log")).open("xb") as log:
        subprocess.Popen([sys.executable,"-B","-X","utf8",str(Path(__file__).resolve()),
                          str(workspace),str(server),digest], stdin=subprocess.DEVNULL,
                         stdout=log,stderr=subprocess.STDOUT,creationflags=HIDDEN)
    started = _server(server,data,"game.net.start",
                      dict(listen="127.0.0.1:0",profile="island",seed=7,realtime=False))
    identity = _identity(path)
    if (started["authority_epoch"] != identity["authority_epoch"]
            or started["server_pid"] != identity["pid"] or started["endpoint"] != identity["endpoint"]):
        raise RuntimeError("不屬於這次啟動的伺服器")
    _ACTIVE[workspace] = (server,digest,identity)
    try:
        if [i["instance_id"] for i in started["items"] if i["ready"]] != TARGETS:
            raise RuntimeError("來源與目的實例未就緒")
        evidence = dict(server_sha256=digest, server=str(server), **identity)
        (out/(workspace.name+"-harbor-server.json")).write_text(json.dumps(evidence),encoding="utf8")
        packet = call(workspace,"game.net.join",[SOURCE],
                      dict(caller="alice",role="player",player_id="alice"))
        joined = result(packet)
        if joined["authority_epoch"] != identity["authority_epoch"] or not joined["items"][0]["ready"]:
            raise RuntimeError("加入的伺服器世代不符或角色未就緒")
        return {"alice":packet}
    except Exception:
        cleanup(workspace,server)
        raise


def cleanup(workspace: Path, server_exe: Path):
    workspace, server, data, path = _paths(workspace,server_exe)
    if workspace not in _ACTIVE:
        return
    original,digest,identity = _ACTIVE[workspace]
    if original != server:
        raise ValueError("必須使用該副本啟動時的伺服器")
    _drain(server,data,path,digest,identity)
    del _ACTIVE[workspace]


if __name__ == "__main__":
    _watch(*sys.argv[1:])
