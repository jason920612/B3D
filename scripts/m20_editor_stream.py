"""以編輯器共用 CLI、私有工作區及內嵌專服驗證兩個一般連線的逐步推送。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def check(value, label):
    if not value:
        raise ValueError(label)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verify(report, host, server, handshake):
    check(report["host_sha256"] == host and report["server_sha256"] == server, "editor binaries")
    check(report["handshake"] == handshake and report["shutdown"] is True, "authority or shutdown")
    check(set(report["subscriptions"]) == {"player", "spectator"}, "peer roles")
    for row in report["subscriptions"].values():
        check(row["ticks"] == [1,2,3] and row["applied_tick"] == row["view_tick"] == 3,
              "incomplete stream")
        check(len(row["applied_digest"]) == 64 and
              row["applied_digest"] == row["visible_digest"] == row["server_digest"], "replica mismatch")


def subscriptions(item):
    rows = {}
    with ThreadPoolExecutor(2) as pool:
        active = {}
        for role,caller in (("player","p1"), ("spectator","viewer")):
            joined = item("join", caller=caller, role=role)
            check(joined["ready"] and joined["role"] == role, "join failed")
            peer = dict(caller=caller, connection_id=joined["connection_id"],
                        authority_epoch=joined["authority_epoch"])
            result = pool.submit(item, "stream", ticks=3, **peer)
            deadline = time.monotonic()+15
            while not item("inspect", fields=["streaming"], **peer).get("streaming"):
                if result.done():
                    result.result()
                    raise ValueError("premature stream completion")
                check(time.monotonic()<deadline, "subscription deadline")
                time.sleep(.03)
            active[role] = (peer,result)
        item("step",ticks=3)
        for role,(peer,pending) in active.items():
            stream = pending.result(timeout=30)
            view = item("inspect",resync=True,**peer)
            check(stream["instance_id"] == "island" and stream["last_tick"] == 3,"stream target")
            samples = stream["samples"]
            last = samples[-1]
            rows[role] = dict(ticks=[s["tick"] for s in samples], view_tick=view["tick"],
                              applied_tick=last["applied_tick"], applied_digest=last["applied_digest"],
                              server_digest=last["server_digest"], visible_digest=view["packet"]["visible_digest"])
    return rows


def run(editor, dedicated, *, journal=None, work=None, client_factory=None):
    host = editor/".runtime/game/build"
    exe = host/"b3d-game.exe"
    sidecar = host/("b3d-server.exe" if os.name == "nt" else "b3d-server")
    check(digest(sidecar) == digest(dedicated), "not the dedicated server product")
    sys.path.insert(0, str(editor))
    from game.editor.client import Client, ROOT
    check(ROOT == editor, "editor imports escaped the staged directory")
    with tempfile.TemporaryDirectory(prefix="m20-stream-", dir=work) as tmp:
        workspace = Path(tmp)/"island"
        subprocess.run([sys.executable, "-B", "-m", "b3d", "workspace", "init", "island",
                        "--path", str(workspace), "--json"], cwd=editor, check=True, capture_output=True,
                       env={**os.environ, "PYTHONPATH":str(editor), "PYTHONDONTWRITEBYTECODE":"1"}, timeout=60)
        config = {"workspace":str(workspace)}
        if journal is not None:
            config.update(journal=str(journal), surface="stream")
        cli = (client_factory or Client)(config)
        check(any(row["operation"]=="game.net.stream" for row in cli.actions), "stream missing from editor actions")

        def request(verb, **params):
            reply = cli.run("game.net."+verb, ["island"], params)
            if not reply.get("success"):
                err = reply["error"]
                raise RuntimeError((verb,err["code"],err["message"]))
            return reply["result"]

        def item(verb, **params):
            only, = request(verb,**params)["items"]
            return only

        # 與 check_m20_headless.py 同用預設世界，種子與 NPC 開關也屬於握手摘要。
        start = request("start", listen="127.0.0.1:0")
        try:
            check(start["server_pid"] > 0 and start["items"][0]["ready"], "server not ready")
            rows = subscriptions(item)
        finally:
            end = request("stop")
        check(start["server_pid"] == end["server_pid"] and end["items"][0]["checkpoint"], "authority changed")
        report = dict(host_sha256=digest(exe), server_sha256=digest(sidecar),
                      handshake=start["items"][0]["handshake"], subscriptions=rows, shutdown=end["shutdown"])
        verify(report,digest(exe),digest(dedicated),report["handshake"])
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("editor", type=Path)
    parser.add_argument("server", type=Path)
    parser.add_argument("output", type=Path)
    options = parser.parse_args()
    check(not options.output.exists(), "choose a new report")
    result = run(options.editor.resolve(strict=True), options.server.resolve(strict=True))
    options.output.parent.mkdir(parents=True, exist_ok=True)
    with options.output.open("x",encoding="utf8",newline="\n") as f:
        json.dump(result,f,indent=2)
        f.write("\n")
    print(options.output,digest(options.output))
