"""M12-A03 延遲必經格、污染預取塊，核對讀取世代及同輸入的連續基準。"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from m12_stream import Trial


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def compare(raw, a, b, reference):
    grouped = {k: [] for k in (a, b, reference)}
    discarded = []
    rejected = []
    for line in raw["requests"]:
        req, reply = line["request"], line["response"]
        owner, = req["targets"]
        require(owner == reply["instance_id"], "response scope")
        if reply["committed"]:
            grouped[owner].append((req["parameters"], reply))
        else:
            rejected.append((owner, reply))
        for item in reply.get("discarded_reads", []):
            discarded.append((owner, item))
    require(raw["gate_held_until_teleport"] and raw["discarded"], "gate")
    require(len(rejected) == len(discarded) == 1 and rejected[0][0] == discarded[0][0] == a,
            "late result scope")
    late = rejected[0][1]
    stale = discarded[0][1]
    require(late["requested_tick"] == late["retry_tick"] == 2 and late["tick"] == 1
            and late["missing"] == ["1,0"] and late["query"]["status"] == "incomplete"
            and late["query"]["missing"] == ["1,0"] and late["query"]["hit"] is None
            and late["failures"]["1,0"]["reason"] == "READ_TIMEOUT", "partial query")
    require(stale["generation"] == late["generation"] == raw["generation"]
            and stale["cell_id"] == "1,0" and stale["status"] == "ready", "discard")
    require([v["tick"] for _, v in grouped[b]] == [1, 2, 3], "other instance")
    positions = [v["sources"]["car"]["position"][0] for _, v in grouped[b]]
    require(positions == [80., 80.5, 81.] and
            all(v["sources"]["car"]["velocity_mps"] == [30., 0., 0.] for _, v in grouped[b]),
            "other vehicle did not move")
    entering = late["sources"]["car"]
    require(entering["position"][0] < 256 <= entering["position"][0]+entering["velocity_mps"][0]/60
            and "cells" not in entering, "timeout was not on the swept seam")
    bad = grouped[b][1][1]
    reason = bad["failures"]["2,0"]["reason"]
    require(reason == "INTEGRITY_ERROR" and "2,0" not in bad["active"] and not bad["missing"]
            and "ahead" not in grouped[b][2][1]["sources"], "prefetch leaked into simulation")
    require(len(grouped[a]) == len(grouped[reference]) == raw["tick"], "replay length")
    fields = ("tick", "revision", "active", "activated", "unloaded", "ready", "events",
              "reference_counts", "query", "bodies", "missing", "sources")
    samples = []
    for tick, (actual, base) in enumerate(zip(grouped[a], grouped[reference], strict=True), 1):
        args, result = actual
        expected_args, expected = base
        require(args == expected_args and result["tick"] == expected["tick"] == tick, "input sequence")
        require(not result["missing"] and not result["failures"], "new failure")
        payload = {k: result.get(k) for k in fields}
        require(payload == {k: expected.get(k) for k in fields}, f"visible state divergence at {tick}")
        require(result["active"] == (["0,0"] if tick == 1 else ["1,0"] if tick == raw["tick"]
                                     else ["3,0"]), f"wrong active set at {tick}")
        stamp = sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        samples.append(dict(tick=tick, generation=result["generation"], visible_sha256=stamp,
                            active=result["active"], references=result["reference_counts"],
                            events=result.get("events", [])))
    require(grouped[a][-1][1]["query"]["status"] == "complete"
            and grouped[a][-1][1]["reads"] == 1, "new read missing")
    return dict(deadline_ms=100, timeout_us=raw["timeout_us"], blocked_tick=late["requested_tick"],
                retained_tick=late["tick"], discarded=stale, prefetch_rejection=reason,
                independent_ticks=[1, 2, 3], independent_x_m=positions, crossing=entering, samples=samples)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--build", type=Path, default=Path(".runtime/game/build"))
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    suffix = ".exe" if os.name == "nt" else ""
    host = args.build / ("b3d-game"+suffix)
    runner = args.build / ("b3d-stream-late"+suffix)
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    trial = Trial(host, out)
    revision = trial.build(cells=[f"{x},0" for x in range(4)])
    instances = [trial.create() for _ in range(3)]
    block, = trial.call("world.inspect", summary=True, cells=["2,0"])["cells"]
    require(block["cell_id"] == "2,0", "wrong prefetch cell")
    target = trial.root / "world-shared" / "cells" / block["cell_revision"]
    data = target.read_bytes()
    require(sha256(data).hexdigest() == block["cell_revision"], "unexpected input block")
    # 僅在這次建立的私有工作區改動預取副本，保留 JSON 語意但破壞原始摘要。
    try:
        target.write_bytes(data + b" ")
        subprocess.run([runner.resolve(), trial.root, *instances, out/"native"], check=True, timeout=90)
    finally:
        target.write_bytes(data)
    raw = out/"native"/"late.json"
    summary = compare(json.loads(raw.read_bytes()), *instances)
    prefetch = dict(source_id="ahead", cells=["2,0"], prefetch_only=True)
    teleport = dict(source_id="car", action="teleport", position=[540.,32.,2.], velocity_mps=[30.,0.,0.])
    retried = trial.stream(instances[1], 4, prefetch, teleport)
    require(retried["committed"] and retried["active"] == ["2,0"] and not retried["failures"]
            and retried["reference_counts"]["2,0"] == 2, "prefetch retry")
    summary.update(case="M12-A03", revision=revision, source_restored=digest(target),
                   restored_references=2, host=digest(host), runner=digest(runner),
                   requests=digest(out/"requests.jsonl"), native=digest(raw))
    (out/"report.json").write_text(json.dumps(summary, indent=2)+"\n", encoding="utf8")
    print(json.dumps(dict(ticks=len(summary["samples"]), discarded=summary["discarded"],
                          prefetch=summary["prefetch_rejection"])))


if __name__ == "__main__":
    main()
