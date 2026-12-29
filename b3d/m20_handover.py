"""Supervise a private group of M15 authorities using verified M20 packages."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from .m20_server_package import stage


OPERATIONS = ("game.net.join", "game.net.leave", "game.net.inspect",
              "game.net.step", "game.input.submit")
COMMANDS = ("start", "request", "inspect", "drain", "switch", "recover", "stop")
EXIT = {code: n for n, group in {
    2: "INVALID_ARGUMENT UNSUPPORTED_PROTOCOL EMPTY_TARGET", 3: "NOT_FOUND CAPABILITY_UNAVAILABLE",
    4: "PERMISSION_DENIED", 5: "REVISION_CONFLICT PLAN_EXPIRED IDEMPOTENCY_CONFLICT",
    6: "RESOURCE_EXHAUSTED WORKER_LOST WAIT_TIMEOUT", 8: "PARTIAL"
}.items() for code in group.split()}


class Failure(Exception):
    def __init__(self, code, message, details=None):
        self.error = {"code": code, "message": message, "details": details or {}}
        super().__init__(message)


def check(allowed, message, code="REVISION_CONFLICT"):
    if not allowed:
        raise Failure(code, message)


@contextmanager
def exclusive(path):
    with path.open("a+b") as stream:
        try:
            if os.name == "nt":
                import msvcrt
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise Failure("WAIT_TIMEOUT", "Authority is busy") from error
        yield


def commit(path, state):
    temp = path.with_name(uuid4().hex + ".tmp")
    with temp.open("x", encoding="utf-8") as stream:
        json.dump(state, stream, ensure_ascii=True, sort_keys=True)
        stream.flush()
        os.fsync(stream)
    os.replace(temp, path)
    if os.name != "nt":
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def checkpoint(package):
    return Path(package["data"]) / "network" / "checkpoint.json"


def offline(package):
    # Match the sharing mode of network/transport.cpp::Authority. A stale
    # endpoint.json alone cannot establish whether the writer still exists.
    path = checkpoint(package).with_name("authority.lock")
    if not path.parent.is_dir():
        return True
    try:
        with exclusive(path):
            return True
    except (Failure, PermissionError):
        return False


def command(package, operation, target):
    return native(package, {"protocol": "1.0", "request_id": uuid4().hex,
                            "operation": operation, "parameters": {}, "targets": [target]})


@contextmanager
def native_environment():
    """Do not forward the frozen controller's library search path to the M15 host."""
    bundle = getattr(sys, "_MEIPASS", None)
    if not bundle:
        yield None
        return
    env = os.environ.copy()
    if os.name != "nt":
        original = env.pop("LD_LIBRARY_PATH_ORIG", None)
        if original is None:
            env.pop("LD_LIBRARY_PATH", None)
        else:
            env["LD_LIBRARY_PATH"] = original
        yield env
        return
    import ctypes
    set_directory = ctypes.WinDLL("kernel32", use_last_error=True).SetDllDirectoryW
    set_directory.argtypes = [ctypes.c_wchar_p]
    set_directory.restype = ctypes.c_int
    env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep)
                                 if p and not Path(p.strip('"')).is_relative_to(bundle))
    if not set_directory(None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield env
    finally:
        if not set_directory(bundle):
            raise ctypes.WinError(ctypes.get_last_error())


def native(package, request):
    exe = Path(package["executable"])
    check(hashlib.sha256(exe.read_bytes()).hexdigest() == package["sha256"],
          "Managed server executable changed", "PERMISSION_DENIED")
    with native_environment() as env:
        result = subprocess.run([str(exe), "--root", package["data"], "--request"],
                                cwd=exe.parent, env=env, input=json.dumps(request).encode() + b"\n",
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    reply = json.loads(result.stdout)
    if not reply["success"]:
        error = reply["error"]
        raise Failure(error["code"], error["message"], error.get("details"))
    return reply["result"]


def activate(package, targets, previous=None):
    ticks = {}
    if previous is not None:
        check(checkpoint(package).is_file(), "Missing saved authority checkpoint")
    for target in targets:
        try:
            result = command(package, "game.net.inspect", target) if not offline(package) else None
        except Failure as error:
            if error.error["code"] != "NOT_FOUND":
                raise
            result = None
        if result is None:
            result = command(package, "game.net.start", target)
        item = result["items"][0]
        check(item["handshake"] == package["handshake"], "Live M15 contract mismatch")
        ticks[target] = item["tick"]
        if previous is not None:
            check(item["tick"] >= previous[target], "Checkpoint regressed")
    return ticks


def halt(package, targets):
    for target in targets:
        if offline(package):
            break
        try:
            result = command(package, "game.net.stop", target)
        except Failure as error:
            if error.error["code"] != "NOT_FOUND":
                raise
            continue
        check(not result["items"][0]["draining"], "Pending inputs", "WAIT_TIMEOUT")
    check(offline(package), "Writer still active", "WAIT_TIMEOUT")


def snapshot(package, targets):
    data = checkpoint(package).read_bytes()
    worlds = json.loads(data)["state"]["worlds"]
    check(set(worlds) == set(targets), "Incomplete authority checkpoint")
    check(all(not world["active"] for world in worlds.values()),
          "Unclean shutdown. Recover the previous authority first")
    return data, {name: world["tick"] for name, world in worlds.items()}


def prepare(root, args):
    directory = root / uuid4().hex
    directory.mkdir(mode=0o700)
    try:
        package = stage(args.index.absolute(), args.index_sha256, directory / "server")
    except ValueError as error:
        raise Failure("PERMISSION_DENIED", str(error)) from error
    package["data"] = str(directory / "state")
    return package


def describe(state):
    current = state["current"]
    return {**{key: state[key] for key in ("phase", "generation", "targets", "ticks")},
            **{key: current[key] for key in ("release_id", "sha256", "index_sha256", "handshake")},
            "authority_locked": not offline(current), "last_switch": state.get("last_switch")}


def restore(path, state):
    if state["phase"] == "switching":
        halt(state["pending"], state["targets"])
        del state["pending"]
    state["ticks"] = activate(state["current"], state["targets"], state["ticks"] or None)
    state["phase"] = "running"
    commit(path, state)


def switch(path, state, package):
    current, targets = state["current"], state["targets"]
    check(current["release_id"] != package["release_id"], "Already running this release")
    check(current["handshake"] == package["handshake"], "Incompatible release handshake")
    state.update(phase="switching", pending=package)
    commit(path, state)
    try:
        halt(current, targets)
        data, ticks = snapshot(current, targets)
        copy = checkpoint(package)
        copy.parent.mkdir(parents=True)
        with copy.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        check(activate(package, targets, ticks) == ticks, "Checkpoint tick mismatch")
    except (Failure, OSError, ValueError, KeyError, subprocess.SubprocessError):
        restore(path, state)
        raise
    del state["pending"]
    state.update(phase="running", generation=state["generation"] + 1, current=package,
                 ticks=ticks, last_switch={"from": current["release_id"], "to": package["release_id"],
                 "checkpoint_sha256": hashlib.sha256(data).hexdigest(), "ticks": ticks})
    commit(path, state)


def run(path, args, request=None):
    action = args.action
    if action == "start":
        check(not path.exists(), "Service already initialized")
        check(0 < len(args.target) <= 32 and len(set(args.target)) == len(args.target)
              and all(args.target), "Invalid authority targets", "INVALID_ARGUMENT")
        state = dict(phase="starting", generation=1, current=prepare(path.parent, args),
                     targets=args.target, ticks={})
        commit(path, state)
        restore(path, state)
        return describe(state)
    check(path.exists(), "Unknown authority", "NOT_FOUND")
    state = json.loads(path.read_bytes())
    current = state["current"]
    if action == "inspect":
        return describe(state)
    if action == "recover":
        restore(path, state)
        return describe(state)
    check(state["phase"] in ("running", "draining"), "Recover the service first", "WAIT_TIMEOUT")
    if action == "request":
        check(isinstance(request, dict) and request.get("operation") in OPERATIONS,
              "Unsupported managed operation", "INVALID_ARGUMENT")
        check(isinstance(request.get("targets"), list) and request["targets"]
              and all(t in state["targets"] for t in request["targets"]),
              "Unknown managed instance", "NOT_FOUND")
        check(state["phase"] == "running" or request["operation"] != "game.net.join",
              "Draining existing sessions", "WAIT_TIMEOUT")
        return native(current, request)
    check(args.expected_release_id == current["release_id"], "Release changed")
    check(args.expected_generation in (None, state["generation"]), "Generation changed")
    if action == "switch":
        check(state["phase"] == "draining", "Drain the service first")
        switch(path, state, prepare(path.parent, args))
    else:
        state["phase"] = "draining"
        commit(path, state)
        if action == "stop":
            halt(current, state["targets"])
            state["ticks"] = snapshot(current, state["targets"])[1]
            state["phase"] = "stopped"
            commit(path, state)
    return describe(state)


def main():
    if sys.argv[1:] in (["capabilities"], ["schema"], ["--schema"], ["--capabilities"]):
        print(json.dumps({"commands": COMMANDS, "operations": OPERATIONS, "protocol": "1.0",
                          "platform": "windows-x64" if os.name == "nt" else "linux-x64",
                          "frozen": bool(getattr(sys, "frozen", False)),
                          "max_targets_per_service": 32, "host": "local", "publication": False}))
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in COMMANDS:
        sub = actions.add_parser(action)
        if action in ("start", "switch"):
            sub.add_argument("--index", required=True, type=Path)
            sub.add_argument("--index-sha256", required=True)
        if action == "start":
            sub.add_argument("--target", action="append", required=True)
        if action in ("switch", "drain", "stop"):
            sub.add_argument("--expected-release-id", required=True)
            sub.add_argument("--expected-generation", type=int)
    args = parser.parse_args()
    request_id = uuid4().hex
    try:
        request = json.load(sys.stdin) if args.action == "request" else None
        if isinstance(request, dict):
            request_id = request.get("request_id", request_id)
        root = args.root.resolve()
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with exclusive(root / "service.lock"):
            result = run(root / "service.json", args, request)
        reply = {"success": True, "result": result}
    except Failure as error:
        reply = {"success": False, "error": error.error}
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as error:
        reply = {"success": False, "error": {"code": "EXECUTION_FAILED", "message": str(error)}}
    print(json.dumps({"request_id": request_id, "protocol": "1.0", **reply}))
    return 0 if reply["success"] else EXIT.get(reply["error"]["code"], 7)


if __name__ == "__main__":
    raise SystemExit(main())
