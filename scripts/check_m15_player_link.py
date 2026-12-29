"""核對已授權的原生玩家入口，僅使用回環、臨時身分與獨立私有資料根。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from check_m15 import Server


def exercise(folder, root):
    suffix = ".exe" if os.name == "nt" else ""
    server, client = [folder / ("b3d-" + name + suffix) for name in ("server", "client")]
    schema = [json.loads(subprocess.check_output([exe, "--schema"])) for exe in (server, client)]
    assert schema[0]["player_link"] == schema[1]["player_link"]
    assert schema[1]["player_link"]["default"] is False
    assert not set(schema[1]["operations"]) & {"game.net.invite", "game.net.revoke", "game.net.invite_status"}
    host = Server(server, root / "host")
    user = Server(client, root / "user")
    user.root.mkdir(mode=0o700)
    worlds = ("island", "another")
    call = host.call
    play = user.call

    def invite(name, ttl=300):
        row = call("invite", player_id=name, ttl_seconds=ttl)
        source = host.root / "network" / "players" / (row["grant_id"] + ".json")
        shutil.copy(source, user.root / source.name)
        grant = json.loads(source.read_bytes())
        assert grant["kind"] == "player.v1" and len(grant["handshake"]) == 6
        assert row["player_endpoint"] != owner_endpoint and row["player_endpoint"].startswith("127.0.0.1:")
        assert "key" not in row and "endpoint" not in grant and "server_pid" not in grant
        params = {name: row[name] for name in ["grant_id", "player_id", "authority_epoch", "caller"]}
        return source, dict(params, endpoint=row["player_endpoint"])

    call("start", worlds, seed=71)
    try:
        owner_endpoint = host.records[0]["response"]["result"]["endpoint"]
        assert not (host.root / "network" / "players").exists()
        call("invite", player_id="test", caller="guest", error="PERMISSION_DENIED")
        call("invite", player_id="test", ttl_seconds=0, error="INVALID_ARGUMENT")
        call("invite", player_id="test", role="spectator", error="INVALID_ARGUMENT")
        source, params = invite("first")
        grant_id = params["grant_id"]
        call("invite", player_id="first", error="REVISION_CONFLICT")
        call("invite_status", ("another",), grant_id=grant_id, error="PERMISSION_DENIED")
        play("join", ("another",), role="player", **params, error="PERMISSION_DENIED")
        play("join", role="spectator", **params, error="PERMISSION_DENIED")
        diff = play("join", role="player", handshake={"simulation_digest": "0"*64},
                    **params, error="REVISION_CONFLICT")
        assert diff["differences"]["simulation_digest"]["received"] == "0"*64
        a = play("join", role="player", auto_ack=False, **params)
        play("join", role="player", **params, error="PERMISSION_DENIED")
        conn = dict(params, connection_id=a["connection_id"])
        action = dict(conn, input_seq=1, target_tick=1, actions=[{"action": "interact", "value": True}])
        play("game.input.submit", **action, error="PERMISSION_DENIED")
        assert play("inspect", **conn, ack_baseline=a["packet"]["baseline_id"])["ready"]
        play("game.input.submit", **dict(action, player_id="other"), error="PERMISSION_DENIED")
        second_source, other = invite("second")
        b = play("join", role="player", **other)
        assert b["ready"]
        play("game.input.submit", **dict(action, connection_id=b["connection_id"]), error="PERMISSION_DENIED")
        play("inspect", **conn, fields=["state"], error="PERMISSION_DENIED")
        queued = play("game.input.submit", **action)
        assert queued["status"] == "queued" and queued == play("game.input.submit", **action)
        status = call("invite_status", grant_id=grant_id)
        assert [status[k] for k in ("accepted_joins", "rejected_handshakes", "last_input_seq")] == [1, 1, 1]
        call("step", ticks=1)
        assert play("game.input.submit", **action)["status"] == "applied"
        assert call("inspect", ("another",))["tick"] == 0
        play("leave", **conn)
        assert not source.exists() and call("invite_status", grant_id=grant_id)["left"]
        assert call("revoke", grant_id=grant_id)["revoked"]
        call("invite_status", grant_id=grant_id, error="PERMISSION_DENIED")
        assert call("revoke", grant_id=other["grant_id"])["revoked"]
        assert not second_source.exists() and call("inspect")["connections"] == 0
        short_file, short = invite("short", 2)
        assert play("join", role="player", **short)["ready"]
        deadline = time.monotonic() + 5
        while short_file.exists() and time.monotonic() < deadline:
            time.sleep(.05)
        assert not short_file.exists() and call("inspect")["connections"] == 0
        play("join", role="player", **short, error="PERMISSION_DENIED")
        final, unused = invite("last")
        assert not (user.root / "network" / "endpoint.json").exists()
        forbidden = {"server_pid", "player_endpoint", "state", "tick_priority", "transfer", "key", "checkpoint"}
        for record in user.records:
            reply = record["response"]
            if reply["success"]:
                assert forbidden.isdisjoint(reply["result"])
                assert forbidden.isdisjoint(reply["result"]["items"][0])
    finally:
        call("stop", worlds)
    assert not final.exists()
    return dict(scope="loopback", independent_hosts=False, external_tunnel=False,
                server_sha256=hashlib.sha256(server.read_bytes()).hexdigest(),
                client_sha256=hashlib.sha256(client.read_bytes()).hexdigest(),
                host_calls=len(host.records), player_calls=len(user.records),
                first_player_accepted_joins=status["accepted_joins"],
                first_player_rejected_handshakes=status["rejected_handshakes"],
                input_status="applied", other_world_tick=0,
                cleanup=["leave", "revoke", "expiry", "stop"], passed=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="player-link-") as directory:
        result = exercise(args.folder.resolve(), Path(directory))
    report = json.dumps(result, indent=2)
    if args.output:
        with args.output.open("x", encoding="utf8", newline="\n") as stream:
            stream.write(report + "\n")
    print(report)
