"""在本機 Windows / WSL 的隔離目錄測試 M20-A02。

兩端維持 127.0.0.1。跨作業系統的測試使用 WSL stdin/stdout 傳遞原始已驗證遊戲訊息。
只在新建的測試目錄使用，不變更防火牆或既有端點。
"""
import argparse
import base64
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import platform
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import uuid


def linux(path):
    path = Path(path).resolve()
    if path.drive.lower().startswith(r"\\wsl.localhost"):
        return "/" + "/".join(path.parts[1:])
    return "/mnt/" + path.drive[0].lower() + path.as_posix()[2:]


@contextmanager
def isolated(host, folder):
    if host == "windows":
        with tempfile.TemporaryDirectory(dir=folder.resolve(), prefix="m15-") as tmp:
            yield Path(tmp)
        return
    worker = ("import os,tempfile\n"
              "with tempfile.TemporaryDirectory(prefix='m15-') as path:\n"
              " print(os.environ['WSL_DISTRO_NAME'] + path, flush=True)\n"
              " input()\n")
    with subprocess.Popen(["wsl.exe", "--exec", "python3", "-u", "-c", worker],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        try:
            path = child.stdout.readline().decode().strip()
            if not path or "/tmp/m15-" not in path:
                raise RuntimeError("No private WSL test directory")
            root = Path(f"//wsl.localhost/{path}")
            assert root.drive and root.is_dir()
            yield root
        finally:
            child.communicate(b"\n", timeout=10)


def read_frame(sock, *, allow_local=False):
    def read(n):
        data = bytearray()
        while len(data) < n:
            part = sock.recv(n - len(data))
            if not part:
                raise EOFError("game frame interrupted")
            data.extend(part)
        return bytes(data)
    size = read(4)
    length, = struct.unpack("!I", size)
    # 本機橋接只處理測試帳戶的 local，絕不轉送其他連線的授權檔或選擇器。
    if allow_local and length == 5:
        if read(length) != b"local":
            raise ValueError("unexpected test selector")
        return read_frame(sock)
    if not 64 < length < 1024 * 1024:
        raise ValueError("unexpected test message")
    return size + read(length)


def send_line(stream, frame):
    stream.write(base64.b64encode(frame) + b"\n")
    stream.flush()


def receive_line(stream):
    line = stream.readline()
    if not line:
        raise EOFError("WSL test process stopped")
    return base64.b64decode(line.strip(), validate=True)


def at_server(root, reader, writer):
    record = json.loads((root / "network/endpoint.json").read_bytes())
    host, port = record["endpoint"].split(":")
    assert host == "127.0.0.1"
    while reader.readline() == b"join\n":
        with socket.create_connection((host, int(port)), timeout=12) as server:
            version = record.get("selector_version", 0)
            if version == 1:
                server.sendall(struct.pack("!I", 5) + b"local")
            elif version != 0:
                raise ValueError("unsupported test selector version")
            send_line(writer, read_frame(server))
            request = receive_line(reader)
            method = json.loads(request[68:])["operation"]
            assert method in {"game.net.hello", "game.net.join", "game.net.inspect",
                              "game.net.leave", "game.input.submit"}
            server.sendall(request)
            send_line(writer, read_frame(server))


def at_client(root, reader, writer, stop=None):
    shared = root / "network/endpoint.json"
    record = json.loads(shared.read_bytes())
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(0.2)
        record["endpoint"] = f"127.0.0.1:{listener.getsockname()[1]}"
        local = root / "test-player/network/endpoint.json"
        local.parent.mkdir(parents=True, exist_ok=True)
        with local.open("x", encoding="utf-8") as f:
            json.dump(record, f)
        while stop is None or not stop.is_set():
            if stop is None and (root / "bridge.done").is_file():
                break
            try:
                conn, _ = listener.accept()
            except socket.timeout:
                continue
            with conn:
                conn.settimeout(12)
                writer.write(b"join\n")
                writer.flush()
                conn.sendall(receive_line(reader))
                send_line(writer, read_frame(conn, allow_local=True))
                conn.sendall(receive_line(reader))


@contextmanager
def bridge(root, server):
    import time
    mode, local = ("client", at_server) if server == "windows" else ("server", at_client)
    flags = ["wsl.exe", "--exec", "python3", "-u", linux(__file__), "--worker", mode, linux(root)]
    with subprocess.Popen(flags, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        stop = threading.Event()
        args = (root, proc.stdout, proc.stdin) + ((stop,) if mode == "server" else ())
        thread = threading.Thread(target=local, args=args, daemon=True)
        thread.start()
        ready = root / "test-player/network/endpoint.json"
        try:
            for _ in range(600):
                if ready.is_file() and ready.stat().st_size:
                    break
                if proc.poll() is not None:
                    raise RuntimeError("WSL player test did not start")
                time.sleep(0.05)
            else:
                raise TimeoutError("WSL player test readiness")
            yield root / "test-player"
        finally:
            stop.set()
            if mode == "client":
                (root / "bridge.done").touch()
            else:
                thread.join(3)
                proc.stdin.close()
            proc.wait(timeout=10)
            thread.join(3)


def matrix(windows, linux_dir, out):
    from contextlib import nullcontext
    out.parent.mkdir(parents=True, exist_ok=True)
    files = {}
    for system, folder in [("windows", windows), ("linux", linux_dir)]:
        for role, stem in [("player", "client"), ("server", "server")]:
            name = "b3d-" + stem + (".exe" if system == "windows" else "")
            path = folder / role / name
            if not path.exists():
                path = folder / name
            files[(system, role)] = path.resolve(strict=True)
    data = {"windows": platform.platform(), "linux": subprocess.check_output(
        ["wsl.exe", "--exec", "uname", "-a"], text=True).strip(),
        "artifacts": {f"{s}-{r}": {"path": str(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                      for (s, r), p in files.items()}, "calls": [], "passed": []}

    def rpc(system, product, root, op, targets=("island",), expected=None, **params):
        exe = files[(system, product)]
        command = ([str(exe), "--root", str(root)] if system == "windows" else
                   ["wsl.exe", "--exec", linux(exe), "--root", linux(root)])
        command.append("--request")
        body = dict(protocol="1.0", request_id=str(uuid.uuid4()), operation=op,
                    targets=list(targets), parameters=params)
        child = subprocess.run(command, input=json.dumps(body).encode() + b"\n",
                               capture_output=True, timeout=60)
        if not child.stdout:
            raise RuntimeError((command, child.returncode, child.stderr))
        answer = json.loads(child.stdout)
        data["calls"].append(dict(platform=system, role=product, request=body, response=answer))
        if expected:
            assert answer["error"]["code"] == expected, answer
            return answer["error"]["details"]
        assert answer["success"], answer
        return answer["result"]["items"]

    worlds = ("island", "control")
    try:
        for host in ("windows", "linux"):
            with isolated(host, out.parent) as root:

                def admin(verb, targets=worlds, **params):
                    return rpc(host, "server", root, "game.net." + verb, targets, **params)

                process = None
                if host == "linux":
                    process = subprocess.Popen(["wsl.exe", "--exec", linux(files[(host, "server")]),
                                                "--root", linux(root)], stdout=subprocess.PIPE)
                    if not process.stdout.readline():
                        raise RuntimeError("Linux authority failed to start")
                try:
                    start = admin("start", profile="island", seed=1)
                    assert start[0]["handshake"] == start[1]["handshake"]
                    if "handshake" in data:
                        assert data["handshake"] == start[0]["handshake"]
                    data["handshake"] = start[0]["handshake"]
                    for tick, system in enumerate((host, "linux" if host == "windows" else "windows"), 1):
                        with (bridge(root, host) if system != host else nullcontext(root)) as path:
                            def player(op, **params):
                                return rpc(system, "player", path, op, caller=system, **params)

                            bad = player("game.net.join", role="player", player_id="bad",
                                         handshake={"simulation_digest": "wrong"}, expected="REVISION_CONFLICT")
                            assert "simulation_digest" in bad["differences"]
                            joined = player("game.net.join", role="player", player_id=system)[0]
                            assert joined["ready"] and joined["handshake"] == data["handshake"]
                            peer = dict(connection_id=joined["connection_id"], authority_epoch=joined["authority_epoch"])
                            pending = player("game.input.submit", player_id=system, input_seq=1,
                                             target_tick=tick, actions=[dict(action="move", value=[0, 1])], **peer)
                            assert pending[0]["status"] == "queued"
                            admin("step", ["island"], ticks=1)
                            observed = player("game.net.inspect", **peer)[0]
                            assert observed["tick"] == tick and observed["verdicts"]["1"]["status"] == "applied"
                            player("game.net.leave", **peer)
                            island, control = admin("inspect")
                            assert island["tick"] == tick and island["active_players"] == tick
                            assert control["tick"] == 0 and not control["state"]["players"]
                            data["passed"].append({"player": system, "server": host, "tick": tick,
                                                   "transport": "WSL stdio + loopback" if system != host else "loopback"})
                finally:
                    try:
                        admin("stop")
                    finally:
                        if process:
                            try:
                                process.wait(timeout=10)
                            except subprocess.TimeoutExpired:
                                process.terminate()
                                process.wait(timeout=10)
    finally:
        out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(data["passed"])


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--worker":
        root = Path(sys.argv[3])
        if not root.name.startswith("m15-"):
            raise ValueError("test directory required")
        {"server": at_server, "client": at_client}[sys.argv[2]](root, sys.stdin.buffer, sys.stdout.buffer)
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--windows", type=Path, required=True)
        parser.add_argument("--linux", type=Path, required=True)
        parser.add_argument("--out", type=Path, required=True)
        args = parser.parse_args()
        matrix(args.windows, args.linux, args.out)
