"""M10-A03，以成對 M15 原生用戶端競逐同一輛車的駕駛權。"""
from pathlib import Path
import argparse
from hashlib import sha256
import json
import shutil
from contextlib import contextmanager

from check_m15 import Server

PLAYERS = ("alice", "bob")
WORLDS = ("island", "inland")
INTERACT = [{"action": "interact", "value": True}]


def require(condition, label):
    if not condition:
        raise RuntimeError(label)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def save(path, content):
    with path.open("x", encoding="utf8", newline="\n") as f:
        json.dump(content, f, indent=2, ensure_ascii=False)
        f.write("\n")


@contextmanager
def realm(args, folder, worlds, restore=None):
    folder.mkdir()
    if restore:
        (folder / "network").mkdir()
        shutil.copyfile(restore, folder / "network/checkpoint.json")
    server = Server(args.server.resolve(), folder)
    client = Server(args.client.resolve(), folder)
    try:
        server.call("start", worlds, seed=42, enable_npc=False)
        yield server, client
    finally:
        if server.pid:
            try:
                server.call("stop", worlds)
            finally:
                if server.pid:
                    server.interrupt()
        save(folder / "commands.json", dict(server=server.records, client=client.records))


def join(client, world, player):
    reply = client.call("join", [world], caller=player, role="player", player_id=player)
    require(reply["ready"], "baseline not acknowledged")
    return dict(player_id=player, caller=player, connection_id=reply["connection_id"],
                authority_epoch=reply["authority_epoch"]), reply["closed_seq"]


def submit(client, world, peer, seq, tick, actions):
    return client.call("game.input.submit", [world], **peer, input_seq=seq, target_tick=tick,
                       actions=actions)


def before_car(trace):
    actions = []
    fuse = None
    with trace.open(encoding="utf8") as f:
        start = json.loads(next(f))
        require(start["format"] == "island.trace.1" and start["initial"]["seed"] == 42, "trace seed")
        for line in f:
            row = json.loads(line)
            require(row["tick"] == len(actions) + 1, "nonconsecutive inputs")
            if row["observation"]["driving"]:
                require(fuse and row["actions"] == INTERACT, "car entry")
                return actions, fuse
            actions.append(row["actions"])
            if not fuse and row["observation"]["fuses"] == 1:
                fuse = len(actions)
    raise ValueError("recording has no car entry")


def play(server, client, worlds, peers, seq, frames, base):
    # 每一個動作都由客戶端提交。專服以五十步一批排程，落在六十四筆序號窗內。
    for offset in range(0, len(frames), 50):
        block = frames[offset:offset+50]
        for i, row in enumerate(block):
            for p, (world, peer) in peers.items():
                seq[p] += 1
                reply = submit(client, world, peer, seq[p], base+offset+i+1, row[p])
                require(reply["status"] == "queued", reply)
        server.call("step", worlds, ticks=len(block))
        print("advanced", worlds, base+offset+len(block), flush=True)


def inspect_state(folder, world="island"):
    return json.loads((folder / "network/checkpoint.json").read_bytes())["state"]["worlds"][world]


def prepare(args, folder):
    actions, fuse = before_car(args.trace)
    with realm(args, folder, WORLDS) as (server, client):
        peers = {}
        seq = {}
        for world, player in zip(WORLDS, PLAYERS):
            # 避免港口藏寶鑰匙攔截守塔人的互動。鑰匙始終屬於當地的第三人。
            helper, _ = join(client, world, "keeper_guest")
            submit(client, world, helper, 1, 1, INTERACT)
            server.call("step", [world], ticks=1)
            client.call("leave", [world], caller=helper["caller"], connection_id=helper["connection_id"])
            peer, seq[player] = join(client, world, player)
            peers[player] = world, peer
        play(server, client, WORLDS, peers, seq, [{p:a for p in PLAYERS} for a in actions[:fuse]], 1)
        acquired = {}
        for world, player in zip(WORLDS, PLAYERS):
            w = inspect_state(folder, world)
            matches = [e for e in w["events"] if e.get("target") == "fuse" and
                       e["type"] == "interaction.resolved" and e["result"] == "success"]
            require(len(matches) == 1 and matches[0]["player_id"] == player, matches)
            acquired[player] = matches[0]
        print("acquired", acquired, flush=True)
        transfer = server.call("transfer", ["inland"], player_id="bob", destination_instance_id="island",
                               phase="commit", key="m10-seat-bob")
        require(transfer["status"] == "committed", transfer)
        bob, closed = join(client, "island", "bob")
        require(closed == seq["bob"], "transfer changed sequence")
        peers["bob"] = "island", bob
        # Bob 出現在目的世界的出發點。按原來的行走和跳躍記錄通過已開的倉庫。
        frames = []
        for i, a in enumerate(actions):
            walking = [v for v in a if v["action"] in ("move", "jump", "look")]
            frames.append({"bob":walking, "alice":a if i >= fuse else []})
        play(server, client, ["island"], peers, seq, frames, 1+fuse)
        w = inspect_state(folder)
        actors = {p:w["players"][p] for p in PLAYERS}
        require(w["shared"]["driver"] == "", "seat must be vacant")
        for p, s in actors.items():
            print(p, s["position_m"], s["stage"], flush=True)
            require(not s["driving"] and s["stage"] == "equipped" and s["fuses"] == 1, "eligibility")
        save(folder / "prepared.json", dict(fuses=acquired, tick=w["tick"], seq=seq, transfer=transfer))
    return folder / "network/checkpoint.json"


def record(world):
    actors = {}
    for p in PLAYERS:
        s = world["players"][p]
        actors[p] = {k:s[k] for k in ("driving","stage","position_m","fuses","rewards","cooldown_until")}
    car = {k:world["shared"][k] for k in ("driver","car_position_m","car_velocity","car_yaw","car_angular")}
    return dict(tick=world["tick"], actors=actors, vehicle=car)


def race(args, checkpoint, folder, order, retry=False):
    with realm(args, folder, ["island"], checkpoint) as (server, client):
        peers = {}
        seq = {}
        for p in reversed(PLAYERS):
            peers[p], seq[p] = join(client, "island", p)
        start = record(inspect_state(folder))
        tick = start["tick"]+1
        for p in order:
            seq[p] += 1
            reply = submit(client,"island",peers[p],seq[p],tick,INTERACT)
            require(reply["status"] == "queued", reply)
            require(submit(client,"island",peers[p],seq[p],tick,INTERACT) == reply, "duplicate")
        server.call("step",ticks=1)
        observed = server.call("inspect", after_tick=tick-1)
        events = [e for e in observed["events"] if e.get("target") == "car" and
                  e["type"] == "interaction.resolved"]
        print(folder.name, "events",[(e["player_id"], e["reason"]) for e in events],flush=True)
        winner = min(order)
        expected = [(p,"success","entered") if p == winner else (p,"rejected","seat_occupied")
                    for p in sorted(order)]
        require([(e["player_id"],e["result"],e["reason"]) for e in events] == expected, observed)
        receipts = {}
        for e in events:
            p = e["player_id"]
            r = submit(client,"island",peers[p],seq[p],tick,INTERACT)
            require(r["status"] == "applied" and r["resolved_tick"] == tick and
                    e["event_id"] in r["event_ids"], r)
            receipts[p] = {k:r[k] for k in ("input_seq","received_tick","status","resolved_tick","event_ids")}
        require(server.call("inspect", after_tick=tick-1)["events"] == observed["events"], "extra event")
        entered = record(inspect_state(folder))
        require(entered["vehicle"]["driver"] == winner, "wrong driver")
        for p in PLAYERS:
            require(entered["actors"][p]["driving"] == (p == winner) ==
                    observed["state"]["players"][p]["driving"], "driving mismatch")
        # 輸家逆向油門不能搶走車輛。再以敗方選擇重試測試駕駛權隔離。
        loser = next(p for p in PLAYERS if p != winner)
        controls = {winner:[{"action":"drive","value":1.0}],
                    loser:[{"action":"ui","value":"retry"}] if retry else [{"action":"drive","value":-1.0}]}
        for p in PLAYERS:
            submit(client, "island", peers[p], seq[p]+1, tick+1, controls[p])
        server.call("step",ticks=1)
        driven = record(inspect_state(folder))
        print(folder.name,"after",driven["vehicle"],flush=True)
        return dict(before=start, events=events, receipts=receipts, entered=entered, after=driven)


def release(args, checkpoint, folder, mode):
    """先讓 Alice 駕車，再驗證讓座和 Bob 實際取得座位。"""
    with realm(args, folder, WORLDS, checkpoint) as (server, client):
        a, aseq = join(client, "island", "alice")
        b, bseq = join(client, "island", "bob")
        seat_tick = inspect_state(folder)["tick"] + 1
        for peer, seq in ((a, aseq), (b, bseq)):
            submit(client, "island", peer, seq+1, seat_tick, INTERACT)
        server.call("step", ticks=1)
        timeline = []

        def check_seat(expected, label):
            w = inspect_state(folder)
            holders = [p for p,s in w["players"].items() if s["driving"]]
            shared = w["shared"]["driver"]
            timeline.append(dict(tick=w["tick"], phase=label, driver=shared, drivers=holders))
            require(shared == expected and holders == ([expected] if expected else []), timeline)
            return w

        check_seat("alice","entered")
        if mode == "driver_retry":
            submit(client, "island", a, aseq+2, seat_tick+1, [{"action":"ui","value":"retry"}])
            server.call("step", ticks=1)
            player = inspect_state(folder)["players"]["alice"]
            require(player["position_m"] == player["checkpoint"], "driver did not return to checkpoint")
        elif mode == "leave":
            client.call("leave", caller="alice", connection_id=a["connection_id"])
            server.call("step", ticks=299)
            check_seat("alice","before_grace_expiry")
            server.call("step", ticks=1)
            require("alice" in inspect_state(folder)["dormant"], "driver still active")
        elif mode == "transfer":
            params = dict(player_id="alice",destination_instance_id="inland",key="seat-return-alice")
            tx = server.call("transfer",phase="prepare",**params)
            require(tx["status"] == "prepared",tx)
            check_seat("alice","prepared")
            tx = server.call("transfer",phase="commit",**params)
            require(tx["status"] == "committed",tx)
            remote = inspect_state(folder,"inland")
            require(remote["shared"]["driver"] == "" and not remote["players"]["alice"]["driving"],
                    "transferred driver owns destination seat")
        else:
            raise ValueError(mode)

        vacant = check_seat("",mode)
        submit(client, "island", b, bseq+2, vacant["tick"]+1, INTERACT)
        server.call("step", ticks=1)
        w = check_seat("bob","reclaimed")
        event = [e for e in w["events"] if e["tick"] == w["tick"] and e.get("target") == "car"]
        require(len(event) == 1 and event[0]["reason"] == "entered", event)
        if mode == "leave":
            _, closed = join(client, "island", "alice")
            require(closed == aseq+1, "lost receipt after reconnect")
            server.call("step", ticks=1)
            check_seat("bob","previous_driver_rejoined")
        print(mode, timeline, flush=True)
        return dict(timeline=timeline, entry=event[0])


def suite(args, root, checkpoint):
    original = digest(checkpoint)
    branches = {}
    for name, order, retry in (("normal", PLAYERS, False), ("reversed", PLAYERS[::-1], False),
                               ("solo", ("bob",), False), ("retry", PLAYERS, True)):
        branches[name] = race(args, checkpoint, root / name, order, retry)
    require(branches["normal"] == branches["reversed"], "arrival order changed a verdict or state")
    normal = branches["normal"]["after"]["vehicle"]
    require(normal["driver"] == "alice" and normal["car_velocity"][0] > 0, normal)
    require(branches["solo"]["entered"]["vehicle"]["driver"] == "bob", "Bob cannot use the car")
    require(branches["solo"]["after"]["vehicle"]["car_velocity"] == normal["car_velocity"],
            "passenger changed vehicle acceleration")
    # 重試前後只有步行者能回到檢查點。不得重設另一位玩家的權威駕駛狀態或車速。
    state = inspect_state(root / "retry")
    require(state["players"]["bob"]["position_m"] == state["players"]["bob"]["checkpoint"],
            "losing player did not retry")
    require(state["players"]["alice"]["driving"] and not state["players"]["bob"]["driving"],
            "actor seat ownership changed")
    preserved = branches["retry"]["after"]["vehicle"] == normal
    if args.reproduce_foundry:
        require(not preserved and state["shared"]["driver"] == "" and
                state["shared"]["car_velocity"] == [0,0,0], "Foundry regression not reproduced")
    else:
        require(preserved, "retry cleared or altered the other player's vehicle")
        ref = inspect_state(root / "normal")
        for field in ("driver","car_velocity","car_angular","car_control","car_position_m","car_yaw"):
            require(state["shared"][field] == ref["shared"][field], field)

    releases = {mode:release(args, checkpoint, root / mode, mode)
                for mode in ("driver_retry", "leave", "transfer")}
    require(digest(checkpoint) == original, "checkpoint changed during replay")
    inputs = json.loads((root / "base/prepared.json").read_bytes())
    logs = {p.parent.name:digest(p) for p in sorted(root.glob("*/commands.json"))}
    require(len(logs) == 8, "missing raw log")
    return dict(case="M10-A03", seat_order_equal=True, retry_preserved=preserved,
                server_sha256=digest(args.server), client_sha256=digest(args.client),
                trace_sha256=digest(args.trace), checkpoint_sha256=original,
                command_logs_sha256=logs, fuses=inputs["fuses"],
                transfer=inputs["transfer"]["status"], branches=branches, releases=releases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", type=Path, required=True)
    parser.add_argument("--client", type=Path, required=True)
    parser.add_argument("--trace", type=Path, required=True,
                        help="seed 42 standard island.trace.1 up to car entry")
    parser.add_argument("--output", type=Path, required=True, help="new private run directory")
    parser.add_argument("--reproduce-foundry", action="store_true", help="require the exact known defect")
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O for the native transport checks")
    root = args.output.resolve()
    root.mkdir(parents=True)
    checkpoint = prepare(args, root / "base")
    result = suite(args, root, checkpoint)
    save(root / "report.json", result)
    print(json.dumps({"seat_order_equal":result["seat_order_equal"],
                      "retry_preserved":result["retry_preserved"], "output":str(root)}))


if __name__ == "__main__":
    main()
