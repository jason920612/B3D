"""M20-A02 原生玩家與專服採集。只使用受限的玩家邀請及 IPv4 回環端點。"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

if __package__:
    from . import m19_authoring as kit
else:
    import m19_authoring as kit


WORLDS = ("island", "control")
ROLES = ("server", "player")
HEX = re.compile("[a-f0-9]{64}")
require = kit.require
ACTIONS = (("interact", True), ("interact", True), ("ui", "accept"))
HERE = Path(__file__).resolve().parent


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def digest(data):
    return kit.digest(encode(data))


def unique(raw):
    def mapping(items):
        obj = dict(items)
        require(len(obj) == len(items), "pair_duplicate")
        return obj
    return json.loads(raw, object_pairs_hook=mapping)


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def timestamp(value):
    require(value.endswith("Z"), "pair_time")
    return datetime.fromisoformat(value[:-1]+"+00:00")


def identity(data):
    return digest({k: data[k] for k in ("platform", "os", "cpu", "memory", "gpu", "libraries")})


def _endpoint(value):
    match = re.fullmatch(r"127\.0\.0\.1:([1-9][0-9]{0,4})", value)
    require(match and int(match[1]) <= 65535, "pair_loopback")
    return value


def _actor(nonce):
    require(HEX.fullmatch(nonce), "pair_nonce")
    return "field-" + nonce[:24]


def _peer(ticket, address):
    return {**{k: ticket[k] for k in ("grant_id", "authority_epoch", "caller", "player_id")},
            "endpoint": _endpoint(address)}


class Trace:
    """Execute or replay the same deterministic request sequence with bounded polling."""
    def __init__(self, challenge, role, invoke=None, records=None):
        self.nonce = challenge["nonce"]
        self.handshake = challenge["scope"]["handshake"]
        self.actor = _actor(self.nonce)
        self.role = role
        self.invoke = invoke
        self.records = {} if records is None else records
        self.used = set()
        self.epoch = self.pid = None

    def call(self, key, verb, targets=("island",), until=None, **params):
        req = dict(operation="game.net."+verb if "." not in verb else verb, parameters=params,
                   protocol="1.0", targets=list(targets), request_id=self.nonce+"-"+self.role+"-"+key)
        deadline = time.monotonic() + 290
        self.used.add(key)
        while True:
            if self.invoke:
                answer = self.invoke(req)
            else:
                record = self.records[key]
                require(encode(record["request"]) == encode(req), "pair_request")
                answer = record["response"]
            require(answer["request_id"] == req["request_id"] and answer["success"] is (key != "wrong"),
                    "pair_response_"+key)
            if key == "wrong":
                error = answer["error"]
                details = error["details"]
                if "items" in details:
                    details = details["items"][0]["error"]["details"]
                require(error["code"] == "REVISION_CONFLICT" and details["differences"] == {
                    "simulation_digest": {"expected": self.handshake["simulation_digest"],
                                          "received": "0"*64}}, "pair_wrong_build")
                value = None
            else:
                result = answer["result"]
                items = result["items"]
                if self.epoch is None:
                    self.epoch = result["authority_epoch"]
                require(self.epoch and result["authority_epoch"] == self.epoch
                        and [i["instance_id"] for i in items] == list(targets)
                        and all(i["authority_epoch"] == self.epoch and "error" not in i for i in items),
                        "pair_authority")
                if self.role == "server":
                    if self.pid is None:
                        self.pid = result["server_pid"]
                    require(type(self.pid) is int and self.pid > 0 and result["server_pid"] == self.pid
                            and result.get("shutdown", False) is (verb == "stop"), "pair_process")
                value = items[0] if len(items) == 1 else items
            if until is None or until(value):
                break
            require(self.invoke and time.monotonic() < deadline, "pair_pending_"+key)
            time.sleep(.25)
        if self.invoke:
            self.records[key] = dict(request=req, response=answer)
        return value

    def server(self, offer=None):
        start = self.call("start", "start", WORLDS, profile="island", seed=1, listen="127.0.0.1:0")
        require(all(w["tick"] == 0 and w["handshake"] == self.handshake for w in start), "pair_start")
        before = self.call("before", "inspect", WORLDS)
        require(all(i["tick"] == i["active_players"] == i["connections"] == 0 for i in before),
                "pair_before")
        ticket = self.call("invite", "invite", player_id=self.actor, ttl_seconds=300)
        grant = ticket["grant_id"]
        require(ticket["player_id"] == self.actor and ticket["caller"] and grant, "pair_invite")
        _endpoint(ticket["player_endpoint"])
        if offer:
            offer(ticket, self.pid)
        state = self.call("status", "invite_status", grant_id=grant, until=lambda x: x["last_input_seq"] == 3)
        require(state["rejected_handshakes"] == state["accepted_joins"] == 1 and state["connection_id"]
                and state["left"] is False, "pair_order")
        waiting, initial = self.call("ready", "inspect", WORLDS)
        require(waiting["tick"] == 0 and waiting["active_players"] == waiting["connections"] == 1
                and initial["state"] == before[1]["state"], "pair_join_state")
        self.call("advance", "step", ("control",), ticks=4)
        frozen, control = self.call("after", "inspect", WORLDS)
        require(frozen["tick"] == 0 and waiting["state"] == frozen["state"] and control["tick"] == 4
                and control["active_players"] == 0 and not control["state"]["key_owner"], "pair_control")
        self.call("step", "step", ticks=3)
        island, untouched = self.call("inspect", "inspect", WORLDS)
        require(island["tick"] == 3 and island["active_players"] == 1
                and island["state"]["key_owner"] == self.actor
                and any(e["type"] == "quest.changed" and e["result"] == "accepted" for e in island["events"])
                and untouched["state"] == control["state"] and untouched["tick"] == 4
                and untouched["active_players"] == 0, "pair_isolation")
        self.call("left", "invite_status", grant_id=grant, until=lambda x: x["left"] is True)
        closed = self.call("revoke", "revoke", grant_id=grant)
        require(closed["revoked"] is True and closed["left"] is True
                and all(closed[k] == state[k] for k in ("accepted_joins", "rejected_handshakes",
                                                         "last_input_seq", "connection_id")), "pair_revoke")
        self.call("stop", "stop", WORLDS)
        return ticket, state["connection_id"], island["events"]

    def player(self, ticket, address):
        peer = _peer(ticket, address)
        self.epoch = peer["authority_epoch"]
        require(peer["player_id"] == self.actor, "pair_player")
        self.call("wrong", "join", role="player", handshake={"simulation_digest": "0"*64}, **peer)
        join = self.call("join", "join", role="player", **peer)
        require(join["ready"] is True and join["handshake"] == self.handshake and join["tick"] == 0,
                "pair_join")
        peer["connection_id"] = join["connection_id"]
        actions = []
        for i, (action, value) in enumerate(ACTIONS, 1):
            steps = [dict(action=action, value=value)]
            item = self.call("input"+str(i), "game.input.submit", target_tick=i, input_seq=i, actions=steps, **peer)
            require(item["status"] == "queued" and item["input_seq"] == i and item["received_tick"] == 0,
                    "pair_input")
            actions.append(dict(target_tick=i, actions=steps))
        result = self.call("inspect", "inspect", until=lambda x: x["closed_seq"] == 3, **peer)
        require(result["tick"] == 3 and result["ready"] is True and result["handshake"] == self.handshake,
                "pair_applied")
        for i, expected in enumerate(actions, 1):
            row = result["verdicts"][str(i)]
            require(row["input"] == expected and row["status"] == "applied"
                    and row["resolved_tick"] == row["input_seq"] == i, "pair_verdict")
        left = self.call("leave", "leave", **peer)
        require(left["closed_seq"] == 3, "pair_leave")
        return join["connection_id"], [eid for row in result["verdicts"].values()
                                       for eid in row.get("event_ids", [])]


def _modules(names, platform):
    required = "kernel32.dll" if platform == "windows-x64" else "libc.so.6"
    forbidden = ("user32.", "gdi32", "d3d", "dxgi.", "vulkan", "winmm.", "xaudio", "opengl32.",
                 "mmdevapi", "audioses", "libx11.", "libwayland", "libsdl", "libasound.", "libpulse",
                 "libvulkan.", "libgl.")
    require(required in names and all(n == n.lower() and "/" not in n and "\\" not in n
            and not n.startswith(forbidden) for n in names), "pair_headless")


def _machine(scope, role, run):
    record = run["machine"]
    link = run["player_link"]
    require(link["default"] is False and link["transport"] == "tcp.loopback"
            and link["authentication"] == "M15 HMAC" and link["max_instances_per_grant"] == 1
            and set(link["operations"]) == {"game.net.join", "game.net.leave", "game.net.inspect",
                                           "game.input.submit"}, "pair_link_contract")
    require(record["schema"] == "b3d.machine.1" and record["environment"] in ("native", "unknown")
            and record["shared_host"] is not True and record["platform"] == scope[role]["platform"]
            and record["release_id"] == scope["release_id"] and record["index_sha256"] == scope["index_sha256"]
            and identity(record) == scope[role]["identity_sha256"]
            and timestamp(run["started_at"]) <= timestamp(record["measured_at"])
            <= timestamp(run["finished_at"]), "pair_machine")
    if role == "server":
        require(not record["gpu"]["adapters"] and not record["gpu"].get("render_node_access"), "pair_server_gpu")
        _modules(run["modules"], record["platform"])


def replay(challenge, runs):
    server, player = [Trace(challenge, role, records=runs[role]["trace"]) for role in ROLES]
    ticket, connection, events = server.server()
    actual, observed = player.player(ticket, runs["player"]["endpoint"])
    require(server.used == server.records.keys() and player.used == player.records.keys()
            and connection == actual and server.epoch == player.epoch
            and observed and observed == [e["event_id"] for e in events if e.get("player_id") == server.actor]
            and any(e["type"] == "quest.changed" and e["result"] == "accepted"
                    and e["event_id"] in observed for e in events),
            "pair_cross_trace")
    return server.epoch


def validate_pair(challenge, runs):
    scope = challenge["scope"]
    require(scope["server"]["identity_sha256"] != scope["player"]["identity_sha256"], "pair_same_machine")
    for role in ROLES:
        require(runs[role]["mode"] == "independent", "pair_rehearsal")
        _machine(scope, role, runs[role])
    require(runs["server"]["player_link"] == runs["player"]["player_link"], "pair_link_mismatch")
    return replay(challenge, runs)


def _probe(index, pin, output):
    if os.name == "nt":
        cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", HERE/"m20_machine.ps1",
               "-OutputFile", output, "-Index", index, "-TrustedIndexSha256", pin]
    else:
        cmd = ["bash", HERE/"m20_machine.sh", output, index, pin]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, timeout=120)
    return unique(output.read_bytes())


def _loaded(pid):
    if os.name == "nt":
        names = subprocess.check_output(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                                         f"(Get-Process -Id {int(pid)}).Modules.ModuleName"],
                                        text=True, timeout=20).splitlines()
    else:
        names = [Path(row.split()[-1]).name for row in Path(f"/proc/{int(pid)}/maps").read_text().splitlines()
                 if ".so" in row]
    return sorted({name.lower() for name in names})


def _native(binary, root, run=None):
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "PULSE_SERVER")}
    schema = unique(subprocess.check_output([binary, "--schema"], env=env, timeout=15))
    require(schema["player_link"]["transport"] == "tcp.loopback", "pair_link_missing")
    if run is not None:
        run["player_link"] = schema["player_link"]

    def invoke(req):
        task = subprocess.run([binary, "--root", root, "--request"], env=env, input=encode(req)+b"\n",
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        response = unique(task.stdout)
        require(task.returncode == (0 if response["success"] else 5), "pair_native_exit")
        return response

    return invoke


def _execute(role, binary, root, challenge, run, *, offer=None, grant=None, endpoint=None):
    invoke = _native(binary, root, run)
    driver = Trace(challenge, role, invoke)
    if role == "server":
        def publish(ticket, pid):
            run["modules"] = _loaded(pid)
            name = ticket["grant_id"]
            require(re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", name), "pair_grant_id")
            offer(root/"network"/"players"/(name+".json"), ticket["player_endpoint"])

        try:
            driver.server(publish)
        finally:
            if "stop" not in driver.records and (root/"network/endpoint.json").is_file():
                invoke(dict(protocol="1.0", operation="game.net.stop", request_id="pair-cleanup",
                            targets=list(WORLDS), parameters={}))
    else:
        require(grant.resolve() == grant.absolute() and grant.is_file() and grant.stat().st_size <= 8192,
                "pair_grant_file")
        ticket = unique(grant.read_bytes())
        name = ticket["grant_id"]
        require(re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", name) and ticket["instance_id"] == "island"
                and ticket["player_id"] == driver.actor and ticket["handshake"] == driver.handshake,
                "pair_invitation")
        with (root/(name+".json")).open("xb") as file:
            os.chmod(file.name, 0o600)
            file.write(encode(ticket))
        run["endpoint"] = _endpoint(endpoint)
        driver.player(ticket, endpoint)
    run["trace"] = driver.records
    require(b'"key":' not in encode(run["trace"]), "pair_private_material")


def _source(index_path, challenge, role, root):
    scope = challenge["scope"]
    side = scope[role]
    platform = "windows-x64" if os.name == "nt" else "linux-x64"
    require(scope["schema"] == "b3d.field.pair.1" and side["platform"] == platform
            and side["product"] == role, "pair_platform")
    index = unique(kit.pinned(index_path, scope["index_sha256"]))
    row, = [r for r in index["packages"] if r["product"] == role and r["platform"] == platform]
    ext = ".zip" if os.name == "nt" else ".tar.gz"
    require(row["filename"] == f"b3d-{role}-{platform}{ext}", "pair_package")
    require(scope["release_id"] == index["release_id"] and scope["handshake"] == index["compatibility"]["network"]
            and row["artifact_id"] == side["artifact_id"], "pair_original")
    archive = index_path.parent/row["filename"]
    files = kit.archive(kit.pinned(archive, row["artifact_id"]), ext == ".tar.gz")
    manifest = unique(files["manifest.json"])
    require(kit.digest(files["manifest.json"]) == row["manifest_digest"] and
            manifest["network"] == scope["handshake"] and manifest["plan_id"] == index["plan_id"]
            and all(manifest[k] == row[k] for k in ("product", "platform", "build_id")), "pair_manifest")
    name = ("b3d-server" if role == "server" else "b3d-client") + (".exe" if os.name == "nt" else "")
    expected, = [row["sha256"] for row in manifest["files"] if row["path"] == name]
    require(expected == side["binary_sha256"] == kit.digest(files[name]), "pair_executable")
    # Only run the checked standalone executable in a private directory, out of the caller's tree.
    exe = root/name
    with exe.open("xb") as stream:
        stream.write(files[name])
    exe.chmod(0o700)
    require(kit.digest(exe.read_bytes()) == expected, "pair_binary_changed")
    return exe


def capture(args):
    challenge = unique(kit.pinned(args.challenge, args.challenge_sha256))
    scope, role = challenge["scope"], args.role
    side = scope[role]
    require(scope["index_sha256"] == args.index_sha256 and
            timestamp(challenge["issued_at"]) <= datetime.now(timezone.utc)
            < timestamp(challenge["expires_at"]), "pair_challenge")
    run = dict(schema="b3d.field.pair-run.1", role=role, request_digest=digest(challenge),
               mode="independent", binary_sha256=side["binary_sha256"],
               identity_sha256=side["identity_sha256"], started_at=stamp())

    def offer(path, address):
        print(json.dumps(dict(player_invitation=str(path), player_endpoint=address)), file=sys.stderr, flush=True)

    with TemporaryDirectory(prefix="b3d-pair-") as tmp:
        root = Path(tmp).resolve()
        exe = _source(args.index, challenge, role, root)
        run["machine"] = _probe(args.index, args.index_sha256, root/"machine.json")
        require(identity(run["machine"]) == side["identity_sha256"]
                and run["machine"]["shared_host"] is not True and run["machine"]["environment"] != "wsl",
                "pair_enrollment")
        _execute(role, exe, root, challenge, run, offer=offer, grant=args.grant, endpoint=args.endpoint)
        require(kit.digest(exe.read_bytes()) == run["binary_sha256"], "pair_binary_changed")
    run["finished_at"] = stamp()
    _machine(scope, role, run)
    with args.output.open("xb") as file:
        file.write(encode(run))
    return digest(run)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=ROLES)
    for name in ("index", "challenge", "output"):
        parser.add_argument("--"+name, type=Path, required=True)
    for name in ("index", "challenge"):
        parser.add_argument("--"+name+"-sha256", required=True)
    parser.add_argument("--grant", type=Path)
    parser.add_argument("--endpoint")
    args = parser.parse_args()
    if (args.role == "player" and not (args.grant and args.endpoint)) or (
            args.role == "server" and (args.grant or args.endpoint)):
        parser.error("Only the player requires --grant and --endpoint")
    try:
        print(capture(args))
        return 0
    except (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError, subprocess.SubprocessError) as exc:
        error = str(exc) if re.fullmatch(r"pair_[a-z_]+", str(exc)) else type(exc).__name__
        print(json.dumps(dict(error=error)), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
