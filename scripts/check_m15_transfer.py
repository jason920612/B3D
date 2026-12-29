"""以兩個獨立執行檔驗證 M15 小島到 M12 海岸公路的移交與回復。"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import tempfile

from check_m15 import Server
from check_m15_live import check, join, submit, subscribe


WORLDS = ("island", "control", "coast")
MOVE = dict(player_id="p1", destination_instance_id="coast", key="coast-west-1")
FORWARD = [{"action": "move", "value": [0, 1]}]
TAKE = [{"action": "interact", "value": True}]
LANDING = [385, 32, 0]


def digest(data):
    return hashlib.sha256(data).hexdigest()


@contextmanager
def scenario(args, capacity=1):
    with tempfile.TemporaryDirectory(prefix="m15-road-") as tmp:
        owner = Server(args.server, Path(tmp))
        player = Server(args.client, Path(tmp))
        try:
            owner.call("start", WORLDS[:2], profile="island", seed=7, listen="127.0.0.1:0", enable_npc=False)
            owner.call("start", ["coast"], profile="coast", capacity=capacity, seed=7, enable_npc=False)
            owner.call("step", ["coast"], ticks=2)
            yield owner, player
            saved = owner.call("stop", WORLDS)
            check(all(w["checkpoint"] for w in saved), "incomplete shutdown")
        finally:
            if owner.pid:
                owner.interrupt()


def checkpoint(owner):
    raw = (owner.root / "network" / "checkpoint.json").read_bytes()
    parsed = json.loads(raw)
    return dict(sha256=digest(raw), state_digest=parsed["digest"],
                ticks={name: w["tick"] for name, w in parsed["state"]["worlds"].items()})


def journal(reply):
    # These fields describe the replying process, not the persisted transaction.
    return {k: v for k, v in reply.items() if k not in {"instance_id", "world_id", "tick", "authority_epoch"}}


def restart(owner, record, evidence):
    before = checkpoint(owner)
    owner.interrupt()
    check(checkpoint(owner) == before, "shutdown modified the durable checkpoint")
    restarted = owner.call("start", WORLDS)
    restored = owner.call("inspect", transfer_id=record["transfer_id"])
    check(restored["transfer"] == record, "transfer record did not survive restart")
    epoch = restored["authority_epoch"]
    check(epoch not in evidence["epochs"] and all(w["authority_epoch"] == epoch for w in restarted),
          "authority did not change atomically")
    check({w["instance_id"]: w["tick"] for w in restarted} == before["ticks"], "restored ticks changed")
    evidence["epochs"].append(epoch)
    evidence["checkpoints"].append(dict(phase=record["status"], **before))


def advance_control(owner):
    step = owner.call("step", ["control"], ticks=5)
    state = owner.call("inspect", ["control"])["state"]
    check(not state["players"] and not state["key_owner"], "transfer reached control island")
    return dict(tick=step["tick"], visible_digest=step["visible_digest"])


def pending_transfer(owner, client, pool, evidence):
    peer = join(client, "island")
    evidence["epochs"].append(peer["authority_epoch"])
    for seq, actions in enumerate((TAKE, TAKE, [{"action": "ui", "value": "accept"}]), 1):
        submit(client, "island", peer, seq, seq, actions)
    owner.call("step", ticks=3)
    before = client.call("inspect", **peer, resync=True)
    initial = before["packet"]["snapshot"]["players"]["p1"]
    pickup, = (e for e in before["events"] if e.get("target") == "lighthouse_key" and e["result"] == "success")
    check(initial["stage"] == "accepted" and initial["inventory"]["lighthouse_key"], initial)
    submit(client, "island", peer, 4, 8, FORWARD)
    stream = subscribe(pool, client, "island", peer, ticks=5, error="PERMISSION_DENIED")
    owner.call("transfer", **MOVE, caller="p1", phase="prepare", error="PERMISSION_DENIED")
    prepared = journal(owner.call("transfer", **MOVE, phase="prepare"))
    stream.result(timeout=10)
    check(prepared["status"] == "prepared" and prepared["key"] and
          prepared["source_tick"] == 3 and prepared["destination_tick"] == 2, prepared)
    check(prepared["progress"]["stage"] == initial["stage"] and
          prepared["closed_seq"] == 4 and prepared["key_event_id"] == pickup["event_id"] and
          prepared["prepared_epoch"] == peer["authority_epoch"] and
          prepared["source_generation"] == initial["generation"], prepared)
    client.call("inspect", **peer, error="PERMISSION_DENIED")
    client.call("join", ["coast"], role="player", caller="p1", error="REVISION_CONFLICT")
    client.call("join", ["coast"], role="player", caller="second", error="RESOURCE_EXHAUSTED")
    owner.call("transfer", **{**MOVE, "destination_instance_id": "control"}, error="IDEMPOTENCY_CONFLICT")
    owner.call("transfer", **{**MOVE, "player_id": "second"}, error="IDEMPOTENCY_CONFLICT")
    evidence["prepared"] = prepared
    return peer, prepared


def build_cell(exe):
    with tempfile.TemporaryDirectory(prefix="m15-m12-") as tmp:
        def call(op, **p):
            request = dict(protocol="1.0", operation="game.world." + op, request_id="coast-" + op,
                           branch="main", workspace="road", targets=["coast"], parameters=p)
            run = subprocess.run([str(exe), "--root", tmp], input=json.dumps(request), text=True,
                                 encoding="utf-8", capture_output=True, timeout=90)
            check(run.returncode == 0, (op, run.stdout[:600], run.stderr[:600]))
            return json.loads(run.stdout)["result"]

        plan = call("plan", cells=["1,0"], parameters={"seed": 7})
        built = call("build", plan_id=plan["plan_id"])
        check(plan["content_digest"] == built["content_digest"] and built["cell_count"] == 1, built)
        files = list((Path(tmp) / "world-shared" / "cells").iterdir())
        check(len(files) == 1, "expected an isolated one-cell build")
        raw = files[0].read_bytes()
        cell = json.loads(raw)
        check(digest(raw) == files[0].name and cell["cell_id"] == "1,0", "M12 content mismatch")
        road, = (e for e in cell["entities"] if e["kind"] == "road")
        body, = (b for b in cell["collision"] if b["entity_id"] == road["entity_id"])
        x, y, z = LANDING
        x -= 256
        segment, = (s for s in road["segments"] if s["x_m"][0] <= x < s["x_m"][1])
        center, half = body["local"], body["half_extent"]
        check(abs(x - center[0]) < half[0] and abs(y - center[1]) < half[1] and z == center[2] + half[2],
              "arrival outside M12 road collision")
        return dict(cell_id=cell["cell_id"], cell_digest=digest(raw), collision_digest=cell["collision_digest"],
                    entity_id=body["entity_id"], generation_key=segment["source_key"], bounds=segment["x_m"],
                    collision=body, segments={s["source_key"]: s["x_m"] for s in road["segments"]})


def verify_landing(spawn, cell):
    check(spawn["cell_id"] == "1,0" and spawn["generation_key"] == "road/span-38" and
          spawn["entity_id"] == "coast/1,0/arterial/coast" and spawn["position_m"] == LANDING, spawn)
    check([int(axis) for axis in spawn["partition"]["cell"]] == [1, 0, 0] and
          spawn["partition"]["local"] == [129, 32, 0], "inconsistent road origin")
    for key in ("cell_id", "generation_key", "entity_id", "cell_digest", "collision_digest"):
        check(cell[key] == spawn[key], ("M12 differs from transfer", key, cell[key], spawn[key]))


def stale_input(client, world, peer):
    client.call("game.input.submit", [world], **peer, input_seq=5, target_tick=3, player_id="p1",
                actions=FORWARD, error="REVISION_CONFLICT")


def inspect_commit(owner, committed):
    source, dest = owner.call("inspect", ["island", "coast"])
    check(not source["state"]["key_owner"] and source["state"]["key_removed"] and
          "p1" not in source["state"]["players"], "source retained ownership")
    check(dest["state"]["key_owner"] == "p1" and list(dest["state"]["players"]) == ["p1"],
          "destination missing owner")
    check(source["key_transaction"] == dest["key_transaction"], "key transaction changed")
    for state in (source, dest):
        events = [e for e in state["events"] if e["type"] == "transfer.committed"]
        check(len(events) == 1 and events[0]["event_id"] == committed["transfer_id"], events)
    return dict(key_transaction=dest["key_transaction"], source_tick=source["tick"], destination_tick=dest["tick"])


def exercise(args, cell, abort):
    item = dict(epochs=[], checkpoints=[], control=[])
    with ThreadPoolExecutor(1) as pool, scenario(args) as (owner, player):
        peer, prepared = pending_transfer(owner, player, pool, item)
        verify_landing(prepared["spawn"], cell)
        item["control"].append(advance_control(owner))
        restart(owner, prepared, item)
        stale_input(player, "island", peer)
        check(journal(owner.call("transfer", **MOVE, phase="prepare")) == prepared, "changed reservation")
        source, target = owner.call("inspect", ["island", "coast"])
        check(source["state"]["key_owner"] == "p1" and "p1" in source["state"]["players"] and
              not target["state"]["players"] and not target["state"]["key_owner"], "partial transfer")
        player.call("join", ["coast"], caller="p1", role="player", error="REVISION_CONFLICT")
        if abort:
            cancelled = journal(owner.call("transfer", **MOVE, phase="abort"))
            check(cancelled["status"] == "aborted" and journal(owner.call("transfer", **MOVE)) == cancelled,
                  "aborted transaction was re-opened")
            back = join(player, "island")
            status = player.call("inspect", **back, resync=True)
            original = status["packet"]["snapshot"]["players"]["p1"]
            check(original["inventory"]["lighthouse_key"] and original["stage"] == "accepted",
                  "aborted transfer lost original progress")
            other = player.call("join", ["coast"], role="player", caller="second")
            check(other["ready"] and status["closed_seq"] == 4, "reservation was not released")
            item["control"].append(advance_control(owner))
            item["aborted"] = cancelled
            return item
        committed = journal(owner.call("transfer", **MOVE))
        check(committed["status"] == "committed" and committed["transfer_id"] == prepared["transfer_id"] and
              committed["committed_epoch"] == item["epochs"][1] and
              committed["progress"] == prepared["progress"] and committed["key_event_id"] == prepared["key_event_id"] and
              committed["mapping"] == {"old": "island/p1", "new": "coast/p1"} and
              committed["activation_tick"] == 3 and committed["spawn"] == prepared["spawn"], committed)
        item["committed"] = committed
        restart(owner, committed, item)
        replayed = journal(owner.call("transfer", **MOVE))
        check(replayed == committed, "changed transfer on retry")
        item["ownership"] = inspect_commit(owner, committed)
        owner.call("transfer", ["coast"], player_id="p1", destination_instance_id="island",
                   key="return-before-activation", error="WAIT_TIMEOUT")
        item["control"].append(advance_control(owner))
        player.call("join", ["island"], caller="p1", role="player", error="REVISION_CONFLICT")
        stale_input(player, "island", peer)
        arrived = join(player, "coast")
        stale_input(player, "coast", {**arrived, "authority_epoch": item["epochs"][1]})
        initial = player.call("inspect", ["coast"], **arrived, resync=True)
        rejected = initial["verdicts"]["4"]
        check(initial["closed_seq"] == 4 and rejected["status"] == "rejected" and
              rejected["reason"] == "transfer", rejected)
        actor = initial["packet"]["snapshot"]["players"]["p1"]
        check(actor["position_m"] == LANDING and actor["partition_id"] == "1,0" and
              actor["partition"] == prepared["spawn"]["partition"] and actor["active_from_tick"] == 3 and
              actor["generation"] == committed["destination_generation"] and
              actor["inventory"]["lighthouse_key"] and actor["stage"] == "accepted", actor)
        item["landing"] = actor
        submit(player, "coast", arrived, 5, 3, FORWARD)
        submit(player, "coast", arrived, 6, 4, [{"action": "ui", "value": "retry"}])
        stream = subscribe(pool, player, "coast", arrived, ticks=2)
        owner.call("step", ["coast"], ticks=1)
        moved = owner.call("inspect", ["coast"])["state"]["players"]["p1"]
        check("active_from_tick" not in moved and moved["position_m"][0] > LANDING[0], moved)
        owner.call("step", ["coast"], ticks=1)
        resumed = stream.result(timeout=10)
        settled = resumed["view"]["players"]["p1"]
        check(settled["position_m"] == LANDING and settled["partition_id"] == "1,0" and
              settled["inventory"]["lighthouse_key"] and settled["stage"] == "accepted", settled)
        check(resumed["last_tick"] == 4 and len(resumed["samples"]) == 2, "destination stream interrupted")
        item.update(moved=moved, restored=settled, previous_input=rejected)
        inspect_commit(owner, committed)
    return item


def reservations(args, cell):
    with scenario(args, capacity=2) as (owner, player):
        join(player, "island")
        player.call("join", ["control"], role="player", caller="p2")
        second = dict(player_id="p2", destination_instance_id="coast", key="coast-west-2")
        first = owner.call("transfer", **MOVE, phase="prepare")
        other = owner.call("transfer", ["control"], **second, phase="prepare")
        verify_landing(first["spawn"], cell)
        alternative = other["spawn"]
        segment = alternative["generation_key"]
        check(segment != first["spawn"]["generation_key"] and alternative["cell_digest"] == cell["cell_digest"],
              "overlapping arrival reservations")
        lo, hi = cell["segments"][segment]
        check(alternative["position_m"] == [256 + (lo + hi) / 2, 32, 0], alternative)
        owner.call("transfer", **MOVE, phase="abort")
        committed = owner.call("transfer", ["control"], **second)
        check(committed["status"] == "committed" and committed["spawn"] == alternative,
              "cancellation displaced the other reservation")
        owner.call("step", ["coast"], ticks=1)
        arrived = owner.call("inspect", ["coast"])["state"]["players"]
        check(list(arrived) == ["p2"] and arrived["p2"]["position_m"] == alternative["position_m"],
              "arrival did not use the second reservation")
        return dict(cancelled=first["spawn"], committed=alternative, arrived=arrived["p2"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", type=Path, required=True)
    parser.add_argument("--client", type=Path, required=True)
    parser.add_argument("--game", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("Run without -O to retain CLI response checks.")
    cell = build_cell(args.game)
    report = dict(platform=platform.system(), transport="tcp.loopback", m12=cell,
                  game_sha256=digest(args.game.read_bytes()),
                  server_sha256=digest(args.server.read_bytes()), client_sha256=digest(args.client.read_bytes()),
                  committed=exercise(args, cell, False), aborted=exercise(args, cell, True),
                  reservations=reservations(args, cell))
    control = report["committed"]["control"]
    check(control == report["aborted"]["control"] and [row["tick"] for row in control] == [5, 10],
          "control island diverged")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(dict(spawn=report["committed"]["landing"]["position_m"],
                          epochs=len(report["committed"]["epochs"]), control=control)))


if __name__ == "__main__":
    main()
