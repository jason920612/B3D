"""M14-A04. Recompute identity, promotion, M12 residency and M9 contact invariants."""
import argparse
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile


def check(ok, label):
    if not ok:
        raise ValueError(label)


def digest(raw):
    return sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def native(host, root, targets, cycles):
    request = dict(protocol="1.0", operation="game.crowd.simulate", targets=targets,
                   request_id=f"landing-{cycles}", parameters=dict(
                       scenario="island.landing", ticks=cycles, workers=2))
    process = subprocess.run([host, "--root", root], input=canonical(request)+b"\n",
                             capture_output=True, timeout=300)
    if not process.stdout:
        raise RuntimeError(process.stderr.decode(errors="replace"))
    packet = json.loads(process.stdout)
    check(packet["request_id"] == request["request_id"], "wrong response")
    if cycles > 100:
        check(not packet["success"] and packet["error"]["code"] == "INVALID_ARGUMENT", "bad cycle limit")
    else:
        check(process.returncode == 0 and packet["success"], packet.get("error"))
        check([item["target"] for item in packet["result"]["items"]] == targets, "targets")
    return dict(request=request, response=packet)


def cli_pair(host):
    root = Path(__file__).resolve().parents[1]
    expected = root / ".runtime/game/build/b3d-game.exe"
    check(host.samefile(expected), "use the workspace's built-in host for the public CLI")

    def call(*args):
        proc = subprocess.run([sys.executable, "-B", "-m", "b3d", *args, "--json"],
                              cwd=root, capture_output=True, timeout=300)
        check(proc.stdout, proc.stderr.decode(errors="replace"))
        packet = json.loads(proc.stdout)
        check(not proc.returncode and packet["success"], packet.get("error"))
        return packet

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        ws = Path(tmp) / "landing"
        call("workspace", "init", "landing", "--path", ws)
        return call("game", "crowd", "simulate", "coast-a", "coast-b", "--scenario",
                    "island.landing", "--ticks", "100", "--workers", "2", "--workspace", ws)


def position(index, cycle):
    return [32 + index % 250 * 1.8 + cycle, 30 + index // 250 * 1.3, 0]


def near(a, b):
    return len(a) == len(b) and math.dist(a, b) < 1e-7


def capsule_depth(p, center, half):
    # The 1.8 m tall avatar has a 0.3 m radius, and a 1.2 m axis.
    origin = [p[0], p[1], p[2]+.9]
    gap = [abs(v-c)-h for v, c, h in zip(origin, center, half)]
    gap[2] -= .6
    separation = math.hypot(*(max(x, 0) for x in gap)) + min(max(gap), 0)
    return .3 - separation


def phase(record, tick, metres, active):
    check(record["tick"] == tick and record["progress_m"] == metres, "coast progression")
    check(record["transactions_verified"] == 1000, "transaction count")
    expect_a = "".join("1" if i in active else "0" for i in range(1000))
    expect_b = "".join("0" if i in active else "1" for i in range(1000))
    check(record["active"] == expect_a and record["abstract"] == expect_b, "identity partition")


def probes(record, points):
    histogram = Counter(int(p[0]//256) for p in points)
    check(record["cells"] == [histogram[k] for k in range(3)], "M12 cell counts")
    check(record["tested"] == record["supported"] == len(points), "M9 road support")


def verify(item, cycles):
    world = item["target"]
    check(world == item["instance_id"] and item["scenario"] == "island.landing", "world mismatch")
    ids = item["residents"]
    check(len(ids) == 1000 and len(item["homes"]) == 10 and
          Counter(r[1] for r in ids) == item["homes"], "generated population")
    for i, (member, _, quest, thing, event) in enumerate(ids):
        check(member == f"resident-{1000+i}" and quest == "quest/"+member and
              thing == "item/"+member and event == world+"/"+member, "transaction identity")
    check(len(item["rounds"]) == cycles, "round count")
    now = 0
    interrupted = min(50, cycles)
    for n, row in enumerate(item["rounds"], 1):
        check(row["cycle"] == n, "wrong cycle")
        phase(row["depart"], now+1, n-1, set())
        phase(row["travel"], now+61, n, set())
        now += 62
        points = [position(i, n) for i in range(1000)]
        probes(row["probes"], points)
        if n != interrupted:
            phase(row["arrival"], now, n, range(1000))
            check(row["waiting"] == row["probes"]["blocked"] == [] and
                  not {"rollback", "retry", "cancelled"}.intersection(row), "unexpected block")
            continue
        blocker, = row["probes"]["blocked"]
        center = blocker["center_m"]
        half = blocker["half_m"]
        check(blocker["body"] == "car" and near(half, [1.75, .85, .86]) and
              near(center, [points[249][0]+1.5, 30, .86]), "M10 car bounds")
        index, = [i for i, p in enumerate(points) if capsule_depth(p, center, half) >= 0]
        person = ids[index][0]
        foot = points[index]
        check(near(blocker["position_m"], foot) and blocker["cell"] == int(foot[0]//256) and
              blocker["span"] == "road/span-"+str(int(foot[0]//10)), "support selection")
        check(abs(blocker["depth_m"]-capsule_depth(foot, center, half)) < 1e-7, "contact depth")
        check(row["waiting"] == [person] and blocker["id"] == person, "blocked identity")
        phase(row["arrival"], now, n, set(range(1000)) - {index})
        hold = row["queue"][person]
        check(list(row["queue"]) == [person] and near(hold, position(index, n-1)) and
              capsule_depth(hold, center, half) < 0, "unsafe queue")
        probes(row["queue_probes"], [hold])
        rollback = row["rollback"]
        check(row["cancelled"]["tested"] == 500 and
              row["cancelled"]["checkpoint"] == rollback["before"] != rollback["after"] and
              rollback["after"] == rollback["replayed"], "promotion rollback")
        now += 1
        phase(row["retry"], now, n, range(1000))
        probes(row["retry_probes"], [foot])
        check(row["retry_waiting"] == row["retry_probes"]["blocked"] ==
              row["queue_probes"]["blocked"] == [], "unexpected retry")
    check(item["tick"] == now, "end tick")
    return dict(world=world, cycles=cycles, tick=now, transaction_records=(cycles*3+1)*1000,
                residents_sha256=digest(canonical(ids)), rounds_sha256=digest(canonical(item["rounds"])),
                interruption=item["rounds"][interrupted-1]["cancelled"],
                block=item["rounds"][interrupted-1]["probes"]["blocked"][0])


def controls(item):
    errors = []
    for key in ("identity", "foreign_event", "unsafe_queue", "penetration", "wrong_cell", "rollback"):
        altered = deepcopy(item)
        row = altered["rounds"][49]
        if key == "identity":
            row["arrival"]["active"] = "1"*1000
        elif key == "foreign_event":
            altered["residents"][249][-1] = altered["residents"][248][-1]
        elif key == "unsafe_queue":
            row["queue"]["resident-1249"] = position(249, 50)
        elif key == "penetration":
            row["probes"]["blocked"][0]["depth_m"] = 0
        elif key == "wrong_cell":
            row["probes"]["cells"][0] += 1
        else:
            row["rollback"]["replayed"] = row["rollback"]["before"]
        try:
            verify(altered, 100)
        except ValueError as exc:
            errors.append({"change": key, "reason": str(exc)})
        else:
            raise ValueError(f"accepted {key}")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cli-pair", action="store_true",
                        help="Repeat 100 cycles in two worlds via the public CLI in this checkout")
    args = parser.parse_args()
    host = args.host.resolve(strict=True)
    args.output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
        run = native(host, root, ["seaside"], 100)
        item, = run["response"]["result"]["items"]
        report = verify(item, 100)
        report["negative_controls"] = controls(item)
        pair = native(host, root, ["coast-a", "coast-b"], 2)
        pair_items = pair["response"]["result"]["items"]
        report["concurrent"] = [verify(entry, 2) for entry in pair_items]
        a, b = [{r[-1] for r in entry["residents"]} for entry in pair_items]
        check(not a.intersection(b), "shared events")
        invalid = native(host, root, ["seaside"], 101)
        report["invalid_cycles"] = invalid["response"]["error"]["code"]
    report["host_sha256"] = digest(host.read_bytes())
    report["evidence"] = {}
    records = [("full", run), ("pair", pair), ("invalid", invalid)]
    if args.cli_pair:
        cli = cli_pair(host)
        items = cli["result"]["items"]
        check([i["target"] for i in items] == ["coast-a", "coast-b"], "CLI ordering")
        report["cli_pair"] = [verify(i, 100) for i in items]
        a, b = [{r[-1] for r in i["residents"]} for i in items]
        check(not a.intersection(b), "shared CLI events")
        for current in items:
            for reference, row in zip(item["rounds"], current["rounds"]):
                # Checkpoints bind to the instance's unique event keys.
                for field in ("depart", "travel", "arrival", "waiting", "probes", "retry", "retry_probes"):
                    check(reference.get(field) == row.get(field), "concurrent landing divergence")
        records.append(("cli-pair", cli))
    for name, data in records:
        raw = canonical(data)
        (args.output/(name+".json")).write_bytes(raw)
        report["evidence"][name] = digest(raw)
    with (args.output/"report.json").open("x", encoding="utf8", newline="\n") as stream:
        print(json.dumps(report, indent=2), file=stream)
    print(report["transaction_records"], "records verified")


if __name__ == "__main__":
    main()
