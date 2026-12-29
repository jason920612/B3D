"""從獨立玩家程序驗證一般遊戲的主動推送、預測及歷史查詢。"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import platform
import subprocess
import tempfile
import time

from check_m15 import Server


def check(condition, details):
    if not condition:
        raise AssertionError(details)


@contextmanager
def session(args, worlds, realtime=False, **config):
    with tempfile.TemporaryDirectory(prefix="m15-live-") as tmp:
        owner = Server(args.server, Path(tmp))
        client = Server(args.client, Path(tmp))
        try:
            owner.call("start", worlds, seed=7, listen="127.0.0.1:0", enable_npc=False,
                       realtime=realtime, **config)
            yield owner, client
            saved = owner.call("stop", worlds)
            check(all(item["checkpoint"] for item in (saved if isinstance(saved, list) else [saved])), saved)
        finally:
            if owner.pid:
                owner.interrupt()


def join(client, world, caller="p1"):
    role = "player" if caller == "p1" else "spectator"
    item = client.call("join", [world], caller=caller, role=role)
    check(item["ready"] and item["role"] == role, item)
    return dict(caller=caller, connection_id=item["connection_id"], authority_epoch=item["authority_epoch"])


def submit(client, world, peer, seq, tick, actions):
    verdict = client.call("game.input.submit", [world], **peer, player_id=peer["caller"],
                          input_seq=seq, target_tick=tick, actions=actions)
    check(verdict["status"] == "queued" and verdict["input_seq"] == seq, verdict)


def subscribe(pool, client, world, peer, **config):
    future = pool.submit(client.call, "stream", [world], **peer, **config)
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if future.done():
            raise AssertionError(("stream ended before first step", future.result()))
        if client.call("inspect", [world], **peer, fields=["streaming"]).get("streaming"):
            return future
        time.sleep(.02)
    raise TimeoutError(f"subscription not established for {world}")


def compare_final(client, world, peer, result, ticks):
    view = client.call("inspect", [world], **peer, resync=True)
    check(result["instance_id"] == world and result["last_tick"] == ticks == view["tick"], world)
    samples = result["samples"]
    check([s["tick"] for s in samples] == list(range(1, ticks+1)), "incomplete sample sequence")
    last = samples[-1]
    check(last["applied_tick"] == ticks and last["applied_digest"] ==
          last["server_digest"] == view["packet"]["visible_digest"], ("final replica differs", last))
    return view


def delivery(args):
    with ThreadPoolExecutor(2) as pool, session(args, ["island"], profile="island") as (owner, client):
        peer = join(client, "island")
        spectator = join(client, "island", "viewer")
        inputs = [dict(tick=1, actions=[{"action": "interact", "value": True}])]
        submit(client, "island", peer, 1, **inputs[0])
        pending = subscribe(pool, client, "island", peer, ticks=720, delivery="loss")
        watching = subscribe(pool, client, "island", spectator, ticks=60)
        start = time.monotonic()
        for chunk in range(12):
            # Alternate movement before and after the missing baseline, then stay still.
            if chunk < 10:
                tick = 60 * chunk + 20
                actions = [{"action": "move", "value": [.5 if chunk % 2 else -.5, 0]}]
                inputs.append(dict(tick=tick, actions=actions))
                submit(client, "island", peer, chunk + 2, tick, actions)
            # Keep the receiver's bounded queue well below its limit. Authority
            # ticks have a fixed 1/60 s step and commit together in small batches.
            for tick in range(chunk*60+12, chunk*60+61, 12):
                time.sleep(max(0, start + tick/60 - time.monotonic()))
                check(owner.call("step", ticks=12)["tick"] == tick, "wrong clock")
            if chunk == 0:
                observation = watching.result(timeout=10)
                compare_final(client, "island", spectator, observation, 60)
                check("inventory" not in json.dumps(observation), "private fields reached spectator")
        result = pending.result(timeout=10)
        view = compare_final(client, "island", peer, result, 720)
        public = client.call("inspect", **spectator, resync=True)
        check("inventory" in json.dumps(view["packet"]) and "inventory" not in json.dumps(public["packet"]),
              "spectator visibility")
        check(view["closed_seq"] == 11 and all(v["status"] == "applied" for v in view["verdicts"].values()),
              "unresolved inputs")
        check(result["lost"] == 60 and result["reordered"] > 0 and result["resyncs"] >= 1,
              "missing packet impairment or recovery")
        samples = result["samples"]
        check(any(s["correction_m"] > 0 for s in samples), "no correction during movement")
        for row in samples:
            tick, applied = row["tick"], row["applied_tick"]
            due = tick
            if tick <= 600:
                due = -1 if tick % 10 == 0 else tick + 3 + 4 * ((tick - tick // 10) % 17 == 0)
            check(row["due_tick"] == due, ("delivery schedule", tick))
            if applied:
                check(0 < applied <= tick and samples[applied-1]["server_digest"] == row["applied_digest"],
                      ("replica divergence", tick, applied))
        recovery = next(s["tick"] for s in samples if s["tick"] > 600 and s["applied_tick"] == s["tick"])
        events = result["events"]
        check(len({e["event_id"] for e in events}) == len(events), "duplicate events")
        check(sum(e.get("target") == "lighthouse_key" and e["result"] == "success" for e in events) == 1,
              "expected one committed pickup")
        check(result["view"]["players"]["p1"]["inventory"]["lighthouse_key"] is True, "missing pickup")
        return dict(samples=samples, inputs=inputs, events=events, recovered_tick=recovery,
                    lost=result["lost"], reordered=result["reordered"], resyncs=result["resyncs"])


def prediction(args):
    worlds = ("predicted", "control")
    with ThreadPoolExecutor(2) as pool, session(args, worlds, profile="platform", capacity=1) as (owner, client):
        peers = {w: join(client, w) for w in worlds}
        viewer = join(client, worlds[0], "viewer")
        inputs = []
        streams = {}
        for begin, end in ((6, 50), (51, 90)):
            for tick in range(begin, end + 1):
                actions = [{"action": "move", "value": [0, 1]}]
                if tick == 6:
                    actions.append({"action": "jump", "value": True})
                inputs.append(dict(tick=tick, actions=actions))
                for world in worlds:
                    submit(client, world, peers[world], tick-5, tick, actions)
            if not streams:
                streams[worlds[0]] = subscribe(pool, client, worlds[0], peers[worlds[0]],
                                               ticks=90, prediction=True, bias_tick=20)
                streams[worlds[1]] = subscribe(pool, client, worlds[1], peers[worlds[1]],
                                               ticks=90, prediction=False)
            steps = owner.call("step", worlds, ticks=45)
            check(all(item["tick"] == (45 if begin == 6 else 90) for item in steps), "clock drift")
        predicted, control = (streams[w].result(timeout=10) for w in worlds)
        for world, run in zip(worlds, (predicted, control)):
            view = compare_final(client, world, peers[world], run, 90)
            check(view["closed_seq"] == 85 and all(v["status"] == "applied" for v in view["verdicts"].values()),
                  "unresolved platform inputs")
        samples = predicted["samples"]
        for a, b in zip(samples, control["samples"]):
            for field in ("position_m", "velocity_mps", "jumped", "support_id", "geometry_version", "impulse_ns"):
                check(a[field] == b[field], ("authority changed", a["tick"], field))
        check([s["tick"] for s in samples if s["jumped"]] == [6], "jump count or timing")
        check(any(s["support_id"] == "platform" for s in samples[:5]), "missing platform")
        check(samples[-1]["impulse_ns"] > 0 and 20 < predicted["disabled_tick"] <= 90, "dynamic contact")
        check(predicted["replayed_ticks"] > 0 and control["replayed_ticks"] == 0 and
              .39 <= samples[19]["correction_m"] <= .41 and samples[20]["correction_m"] < .01 and
              predicted["max_correction_m"] == max(s["correction_m"] for s in samples),
              "missing prediction correction")
        # Replicated positions are rounded to millimetres. Compare against the
        # actual prediction from the preceding frame, not only the reported peak.
        for previous, current in zip(samples[:20], samples[1:21]):
            distance = math.dist(previous["next_position_m"], current["position_m"])
            check(abs(distance - current["correction_m"]) < .001, ("forecast mismatch", current["tick"]))
        world = worlds[0]
        before = owner.call("inspect", [world])["state"]
        shots = []
        for tick, reason, version in ((84, "visible", 1), (85, "occluded", 2), (72, "expired", None)):
            shot = client.call("inspect", [world], **peers[world], shot_tick=tick)["shot"]
            check(shot["query_tick"] == tick and shot["hit"] is (reason == "visible") and
                  shot["reason"] == reason and (version is None or shot["geometry_version"] == version), shot)
            shots.append(shot)
        check(owner.call("inspect", [world])["state"] == before, "historical lookup changed present")
        client.call("inspect", [world], **viewer, shot_tick=84, error="PERMISSION_DENIED")
        client.call("leave", [world], **peers[world])
        client.call("inspect", [world], **peers[world], shot_tick=84, error="PERMISSION_DENIED")
        return dict(inputs=inputs, samples=samples, control=control["samples"], shots=shots,
                    replayed_ticks=predicted["replayed_ticks"], disabled_tick=predicted["disabled_tick"],
                    max_correction_m=predicted["max_correction_m"], impulse_ns=samples[-1]["impulse_ns"])


def realtime(args):
    # No owner step or game.net.inspect loop drives this subscription.
    with session(args, ["island"], profile="island", realtime=True) as (_, client):
        peer = join(client, "island")
        start = time.monotonic()
        result = client.call("stream", **peer, ticks=60)
        duration = time.monotonic() - start
        first, last = result["tick"], result["last_tick"]
        check(last == first + 60 and len(result["samples"]) == 60, "incomplete live delivery")
        for tick, row in enumerate(result["samples"], first + 1):
            check(row["tick"] == tick == row["applied_tick"] and row["applied_digest"] == row["server_digest"],
                  ("real-time replica divergence", tick))
        return dict(start_tick=first, final_tick=last, elapsed_s=duration, frames=len(result["samples"]))


def limits(args):
    with ThreadPoolExecutor(2) as pool, session(args, ["island", "control"], profile="island") as (owner, client):
        peer = join(client, "island")
        other = join(client, "control")
        control = subscribe(pool, client, "control", other, ticks=2)
        overloaded = subscribe(pool, client, "island", peer, ticks=257, error="RESOURCE_EXHAUSTED")
        check(owner.call("step", ticks=257)["tick"] == 257, "backpressure changed authority")
        overloaded.result(timeout=10)
        check(owner.call("step", ["control"], ticks=1)["tick"] == 1, "control clock advanced")
        abandoned = subscribe(pool, client, "island", peer, ticks=2, error="PERMISSION_DENIED")
        client.call("leave", **peer)
        abandoned.result(timeout=10)
        check(owner.call("step", ["control"], ticks=1)["tick"] == 2, "control clock stalled")
        compare_final(client, "control", other, control.result(timeout=10), 2)
        return dict(batch_ticks=257, overflow="RESOURCE_EXHAUSTED", revoked="PERMISSION_DENIED",
                    control_ticks=2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", type=Path, required=True)
    parser.add_argument("--client", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("Run without -O to retain CLI response checks.")
    for exe in (args.server, args.client):
        schema = json.loads(subprocess.check_output([str(exe), "--schema"]))
        check("game.net.stream" in schema["operations"], "stream missing from CLI")
    report = dict(platform=platform.system(), transport="tcp.loopback",
                  server_sha256=hashlib.sha256(args.server.read_bytes()).hexdigest(),
                  client_sha256=hashlib.sha256(args.client.read_bytes()).hexdigest())
    args.out.parent.mkdir(parents=True, exist_ok=True)

    def save():
        args.out.write_text(json.dumps(report, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    report["A03"] = first = delivery(args)
    replay = delivery(args)
    report["first_divergence"] = next((i for i, (a, b) in
        enumerate(zip(first["samples"], replay["samples"]), 1) if a != b), None)
    save()
    check(report["first_divergence"] is None and first["events"] == replay["events"], "live replay mismatch")
    report["A04"] = last = prediction(args)
    report["realtime"] = realtime(args)
    report["limits"] = limits(args)
    save()
    print(json.dumps({"recovered_tick": first["recovered_tick"], "resyncs": first["resyncs"],
                      "correction_m": last["max_correction_m"], "impulse_ns": last["impulse_ns"],
                      "disabled_tick": last["disabled_tick"]}))


if __name__ == "__main__":
    main()
