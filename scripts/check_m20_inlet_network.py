"""以 Inlet、Estuary 與 Causeway 的本機原包，驗證 Windows 和 WSL 兩端 CLI 玩家互通。"""
import argparse
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import uuid

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.cross_m15 import bridge, isolated, linux


WORLDS = ("island", "control")
ACTIONS = (("interact", True), ("interact", True), ("ui", "accept"))


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def originals(folder, name):
    path = folder / "packages/index.json"
    index = json.loads(path.read_bytes())
    network = index["compatibility"]["network"]
    release = dict(release_id=index["release_id"], index_sha256=sha(path),
                   simulation_digest=network["simulation_digest"], binaries={})
    files = {}
    for system in ("windows", "linux"):
        platform = system + "-x64"
        for role in (("player",) if name == "causeway" else ("player", "server")):
            row, = [r for r in index["packages"] if (r["platform"], r["product"]) == (platform, role)]
            archive = path.parent / row["filename"]
            require(archive.parent == path.parent and sha(archive) == row["artifact_id"], "archive mismatch")
            directory = folder / "離線 測試" / platform / role
            manifest = directory / "manifest.json"
            require(sha(manifest) == row["manifest_digest"], "manifest mismatch")
            data = json.loads(manifest.read_bytes())
            require(data["network"] == network and data["platform"] == platform and data["product"] == role,
                    "package role or network mismatch")
            binary = ("b3d-client" if role == "player" else "b3d-server") + (".exe" if system == "windows" else "")
            exe = directory / binary
            record, = [r for r in data["files"] if r["path"] == binary]
            require(sha(exe) == record["sha256"] and json.loads((directory / "handshake.json").read_bytes()) == network,
                    "executable or handshake mismatch")
            release["binaries"][system + "-" + role] = record["sha256"]
            files[name, system, role] = exe.resolve(strict=True)
    return release, files, network


def command(exe, root, system):
    if system == "linux":
        return ["wsl.exe", "--exec", linux(exe), "--root", linux(root)]
    return [str(exe), "--root", str(root)]


def rpc(exe, root, system, operation, targets=("island",), *, reject=False, **params):
    request = dict(protocol="1.0", request_id=str(uuid.uuid4()), operation=operation,
                   targets=list(targets), parameters=params)
    child = subprocess.run([*command(exe, root, system), "--request"], input=json.dumps(request).encode()+b"\n",
                           capture_output=True, timeout=60)
    answer = json.loads(child.stdout)
    require(answer["request_id"] == request["request_id"], operation + " response mismatch")
    if reject:
        require(not answer["success"] and answer["error"]["code"] == "REVISION_CONFLICT", "old client accepted")
        details = answer["error"]["details"]
        if "items" in details:
            details = details["items"][0]["error"]["details"]
        return details["differences"]
    require(answer["success"] and child.returncode == 0, operation + " " + answer.get("error", {}).get("code", "failed"))
    items = answer["result"]["items"]
    require([v["instance_id"] for v in items] == list(targets) and all("error" not in v for v in items),
            operation + " target mismatch")
    return items


@contextmanager
def authority(exe, root, system):
    # Windows starts its authority on demand. On WSL keep the local authority process alive.
    proc = None
    if system == "linux":
        proc = subprocess.Popen(command(exe, root, system), stdout=subprocess.PIPE)

    def admin(verb, targets=WORLDS, **params):
        return rpc(exe, root, system, "game.net." + verb, targets, **params)

    try:
        if proc and not proc.stdout.readline():
            raise RuntimeError("WSL authority failed to start")
        worlds = admin("start", profile="island", seed=1, listen="127.0.0.1:0")
        try:
            yield admin, worlds
        finally:
            admin("stop")
    finally:
        if proc:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=10)
            proc.stdout.close()


def pair(work, files, locks, host, server, client):
    system = "linux" if host == "windows" else "windows"
    result = dict(server=server, server_os=host, client=client, client_os=system)
    actor = "inlet-test"
    with isolated(host, work) as root, authority(files[server, host, "server"], root, host) as (admin, worlds):
        require(all(w["tick"] == 0 and w["handshake"] == locks[server] for w in worlds), "server handshake")
        before, control = admin("inspect")
        with bridge(root, host) as path:
            def player(op, release=client, **params):
                return rpc(files[release, system, "player"], path, system, op, caller=actor, **params)

            # Native clients build their own handshake from game.net.hello. No caller-supplied override.
            if server == "inlet":
                diff = player("game.net.join", "causeway", role="player", player_id=actor, reject=True)
                require(diff == {"simulation_digest": {"expected": locks[server]["simulation_digest"],
                                                       "received": locks["causeway"]["simulation_digest"]}},
                        "wrong Causeway rejection reason")
                denied, untouched = admin("inspect")
                require(denied["tick"] == denied["connections"] == denied["active_players"] == 0
                        and denied["state"] == before["state"] and untouched["state"] == control["state"],
                        "rejected join changed server state")
                result["causeway_client"] = dict(code="REVISION_CONFLICT", field="simulation_digest",
                                                 **diff["simulation_digest"],
                                                 connections_after_rejection=denied["connections"])
            joined, = player("game.net.join", role="player", player_id=actor)
            require(joined["ready"] and joined["tick"] == 0 and joined["handshake"] == locks[client],
                    "client handshake or baseline")
            peer = dict(connection_id=joined["connection_id"], authority_epoch=joined["authority_epoch"])
            inputs = []
            for i, (action, value) in enumerate(ACTIONS, 1):
                fields = dict(target_tick=i, actions=[dict(action=action, value=value)])
                entry, = player("game.input.submit", player_id=actor, input_seq=i, **peer, **fields)
                require(entry["status"] == "queued" and entry["input_seq"] == i and entry["received_tick"] == 0,
                        "input not queued")
                inputs.append(fields)
            waiting, _ = admin("inspect")
            admin("step", ("control",), ticks=4)
            frozen, advanced = admin("inspect")
            require(frozen["tick"] == 0 and waiting["state"] == frozen["state"] and advanced["tick"] == 4,
                    "control simulation affected island")
            steps = []
            for i in range(1, 4):
                step, = admin("step", ("island",), ticks=1)
                replica, = player("game.net.inspect", **peer)
                verdict = replica["verdicts"][str(i)]
                require(replica["handshake"] == locks[client] and replica["ready"]
                        and replica["tick"] == replica["closed_seq"] == step["tick"] == i
                        and verdict["input"] == inputs[i-1] and verdict["status"] == "applied"
                        and verdict["resolved_tick"] == verdict["input_seq"] == i, "input verdict mismatch")
                steps.append(dict(server_tick=step["tick"], client_tick=replica["tick"],
                                  input_seq=verdict["input_seq"], action=verdict["input"]["actions"][0],
                                  status=verdict["status"]))
            island, untouched = admin("inspect")
            require(island["tick"] == 3 and island["state"]["key_owner"] == actor
                    and island["connections"] == island["active_players"] == 1
                    and any(e["type"] == "quest.changed" and e["result"] == "accepted" for e in island["events"])
                    and untouched["state"] == advanced["state"] and untouched["tick"] == 4
                    and untouched["active_players"] == 0, "quest or isolation failure")
            left, = player("game.net.leave", **peer)
            after, _ = admin("inspect")
            require(left["closed_seq"] == 3 and after["connections"] == 0, "leave failure")
            result.update(steps=steps, island_tick=island["tick"], control_tick=untouched["tick"],
                          key_owner=island["state"]["key_owner"], quest="accepted",
                          connections_after_leave=after["connections"])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="包含 inlet、estuary、causeway 的 M20 驗收目錄")
    parser.add_argument("--inlet-index-sha256", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(sys.platform == "win32" and __debug__, "Windows with WSL and Python assertions required")
    require(not args.out.exists(), "choose a new report path")
    require(sha(args.root / "inlet/packages/index.json") == args.inlet_index_sha256, "unexpected Inlet index")
    releases, files, locks = {}, {}, {}
    for name in ("inlet", "estuary", "causeway"):
        releases[name], entries, locks[name] = originals(args.root / name, name)
        files.update(entries)
    require(locks["inlet"] == locks["estuary"] and locks["inlet"]["simulation_digest"] !=
            locks["causeway"]["simulation_digest"], "unexpected network profiles")
    require(len({r["release_id"] for r in releases.values()}) == 3, "three different releases required")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    runs = []
    for host in ("windows", "linux"):
        for server, client in (("inlet", "estuary"), ("estuary", "inlet")):
            runs.append(pair(args.out.parent, files, locks, host, server, client))
            print(host, server, "<-", client, "passed", flush=True)
    report = dict(schema="b3d.inlet.network.1", transport="same-host Windows + WSL, 127.0.0.1 + stdio",
                  player="b3d-client", authority="b3d-server", graphical_player_tested=False,
                  handshake=locks["inlet"], releases=releases, runs=runs)
    with args.out.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
