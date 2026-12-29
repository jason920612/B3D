"""Recompute M15 round timings from raw samples and bind them to the tested preview."""
import argparse
from hashlib import sha256
import json
import math
import re
from pathlib import Path
from statistics import median


def check(ok, message):
    if not ok:
        raise ValueError(message)


def stats(samples):
    check(samples and all(math.isfinite(x) and x >= 0 for x in samples), "invalid sample")
    values = sorted(samples)
    def rank(fraction):
        return values[math.ceil(len(values)*fraction)-1]
    return dict(ticks=len(values), p50_ms=rank(.5), p95_ms=rank(.95), p99_ms=rank(.99),
                max_ms=values[-1], timeouts=sum(x>1000/60 for x in values))


def deadline_groups(raw):
    """Classify the wall-time miss without assuming percentiles can be summed."""
    result = {}
    for name, with_replication in (("simulation_only", False), ("with_replication", True)):
        rows = [(elapsed, waited) for i, (elapsed, waited) in enumerate(
            zip(raw["combined_ms"], raw["dispatch_ms"], strict=True), 1)
                if (i % 3 == 0) == with_replication]
        elapsed = stats([x for x,_ in rows])
        waiting = stats([y for _,y in rows])
        work = stats([x-y for x,y in rows])
        causes = dict(wait_only=0, work_only=0, both_over=0, cumulative=0)
        for end, start in rows:
            if end <= 1000/60:
                continue
            w, t = start > 1000/60, end-start > 1000/60
            causes["both_over" if w and t else "wait_only" if w else "work_only" if t else "cumulative"] += 1
        check(sum(causes.values())==elapsed["timeouts"], "deadline accounting")
        result[name] = dict(combined=elapsed, dispatch=waiting, work=work, misses=causes)
    return result


def worker_summary(raw):
    """Summarize worker wall clocks without converting processor cycles to time."""
    w = raw["workers"]
    check(w["counter_unit"] in ("thread_cycles", "thread_cpu_ns"), "thread counter unit")
    lanes, encoders, joined, delivery = w["lanes"], w["encoders"], w["joined_ns"], w["delivery_ns"]
    count = len(raw["combined_ms"])
    check(len(lanes)==4 and len(encoders)==2 and len(joined)==count and len(delivery)==count//3,
          "worker counts")
    for groups, size in [(lanes,count), (encoders,count//3)]:
        for group in groups:
            check(len(group)==size and all(0<=begin<=end and cpu>=0 for begin,end,cpu in group),
                  "worker interval")
    duration = lambda ns: stats([n/1e6 for n in ns])
    def worker(group):
        return dict(start=duration(x[0] for x in group),
                    elapsed=duration(x[1]-x[0] for x in group),
                    counter_median=median(x[2] for x in group))
    tail, wake = [], []
    for i, barrier in enumerate(joined):
        finish = max(slot[i][1] for slot in lanes)
        check(abs(finish/1e6-raw["simulation_ms"][i])<1e-5, "worker end time")
        wake.append(max(slot[i][0] for slot in lanes[1:]))
        if i%3==2:
            j = i//3
            for k, encoder in enumerate(encoders):
                check(encoder[j][0]>=max(lanes[k][i][1], lanes[k+2][i][1]), "encode before simulation")
            finish=max(slot[j][1] for slot in encoders)
            start, queued, notified = delivery[j]
            check(start==barrier and start<=queued<=notified, "delivery order")
        check(finish<=barrier, "premature barrier")
        tail.append(barrier-finish)
    return dict(counter_unit=w["counter_unit"], lanes=[worker(x) for x in lanes],
                encoders=[worker(x) for x in encoders], latest_helper_start=duration(wake),
                barrier_tail=duration(tail), queue_and_accounting=duration(q-b for b,q,_ in delivery),
                notify=duration(n-q for _,q,n in delivery))


def summarize(row, count):
    raw = row["samples"]
    metrics = {}
    keys = ["actors","bodies","combined","dispatch","replication","simulation"]
    if "encoding" in row or "encoding_ms" in raw:
        keys.append("encoding")
    for key in keys:
        metric = stats(raw[key+"_ms"])
        check(metric["ticks"]==(count//3 if key in ("encoding","replication") else count), key+" sample count")
        check(all(row[key][k]==v for k,v in metric.items()), key+" sample summary mismatch")
        metrics[key] = metric
    worlds = raw["instances_ms"]
    check(set(worlds)=={"island-a","island-b"}, "world membership")
    for name, values in worlds.items():
        metric = stats(values)
        check(len(values)==count and all(row["instances"][name][k]==v for k,v in metric.items()), name)
        check(row["instances"][name]["packets"]==count//3*8, name+" missing updates")
        metrics[name] = metric
    combined = raw["combined_ms"]
    dispatch = raw["dispatch_ms"]
    work = stats([end-begin for end,begin in zip(combined,dispatch)])
    check(row["combined"]["packets"]==count//3*16, "packet count")
    result = dict(metrics=metrics, work_after_dispatch=work, by_cycle=deadline_groups(raw),
                packets=row["combined"]["packets"], bytes=row["combined"]["queued_bytes"],
                coalesced=row["combined"]["coalesced"], max_lag_ms=max(0,max(combined)-1000/60),
                over_budget_before_dispatch=metrics["dispatch"]["timeouts"],
                within_p99_budget=metrics["combined"]["p99_ms"]<=16.67)
    if "workers" in raw:
        result["workers"] = worker_summary(raw)
    return result


def export_samples(source, path):
    # The server concatenates the three warmups, but stores the measured rounds separately.
    load = json.loads(source.read_bytes())["load"]
    with path.open("x", encoding="utf8", newline="\n") as out:
        for r in range(3):
            for j in range(9000):
                warm = j < 1800
                tick = 9000*r+j+1
                i = 1800*r+j if warm else j-1800
                raw = (load["warmup"] if warm else load["rounds"][r])["samples"]
                elapsed = raw["combined_ms"][i]
                dispatch = raw["dispatch_ms"][i]
                row = dict(round=r+1, tick=tick, warmup=warm, clock="steady", unit="ms",
                           scheduled_from_first_tick_ms=(tick-1)*1000/60, combined=elapsed, dispatch=dispatch,
                           work=elapsed-dispatch, simulation=raw["simulation_ms"][i],
                           actors=raw["actors_ms"][i], bodies=raw["bodies_ms"][i],
                           encoding=raw["encoding_ms"][i//3] if "encoding_ms" in raw and tick%3==0 else None,
                           replication=raw["replication_ms"][i//3] if tick%3==0 else None,
                           instances={k:v[i] for k,v in raw["instances_ms"].items()},
                           late=elapsed>1000/60)
                if "workers" in raw:
                    w = raw["workers"]
                    row["workers"] = dict(counter_unit=w["counter_unit"], joined_ns=w["joined_ns"][i],
                                          lanes=[x[i] for x in w["lanes"]])
                    if tick%3==0:
                        row["workers"].update(encoders=[x[i//3] for x in w["encoders"]],
                                              delivery_ns=w["delivery_ns"][i//3])
                print(json.dumps(row,allow_nan=False,separators=(",",":")),file=out)


def input_summary(run):
    server, peers = run["load"], run["clients"]
    source = run.get("input_source")
    if source is None and "inputs" not in server and "inputs_submitted" not in peers:
        check("伺服器注入" in run["scope"], "unknown input source")
        return dict(source="server", verified_client_inputs=False)
    check(source=="clients", "missing client input source")
    if __package__:
        from .m15_endpoint import inputs_accounted
    else:
        from m15_endpoint import inputs_accounted
    check(peers["inputs_accounted"] and inputs_accounted(server, peers, run["target_ticks"]),
          "producer / authority accounting")
    check(all("encoding_ms" in row["samples"] for row in [server["warmup"],*server["rounds"]]),
          "missing encoding times")
    check(peers["inputs_submitted"]==16*run["target_ticks"] and peers["up_bytes"]>0, "input volume")
    return dict(source=source, verified_client_inputs=True, submitted=peers["inputs_submitted"],
                up_bytes=peers["up_bytes"])


def assess(base, build):
    source = base/"server-27000.json"
    run = json.loads(source.read_bytes())
    server, peers = run["load"], run["clients"]
    network = json.loads((base/"evidence/headless-cross.json").read_bytes())
    index = json.loads((base/"packages/index.json").read_bytes())
    for name, product in (("server","server"),("client","player")):
        check(run[name+"_sha256"]==network["artifacts"]["windows-"+product]["sha256"], name+" identity")
    check(sha256((build/"b3d-server.exe").read_bytes()).hexdigest()==run["server_sha256"], "server build")
    fingerprint = re.search('B3D_NET_BUILD=.{1,3}?([0-9a-f]{64})', (build/"build.ninja").read_text("utf8"))[1]
    config = dict(world="benchmark", profile="benchmark", seed=1, bodies=64, build=fingerprint,
                  enable_npc=True, dock_enabled=False)
    expected = dict(index["compatibility"]["network"])
    # lock_for() includes scenario, world, seed and body population, unlike the default island.
    expected["simulation_digest"] = sha256(json.dumps(config,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    check(len(run["initial"])==2 and all(x["handshake"]==expected for x in run["initial"]), "benchmark handshake")
    check(server["cycle"]==server["world_tick"]==run["target_ticks"]==27000, "cycles")
    check(not run["timed_out"] and not server["error"] and server["complete"], "incomplete")
    check(server["first_step_checked"] and server["watchers"]==16 and len(server["rounds"])==3, "workload")
    check(run["tick_rate"]==60 and run["replication_interval"]==3 and
          run["warmup_ticks_per_round"]==1800 and run["measured_ticks_per_round"]==7200, "schedule")
    check(len(peers["clients"])==16 and peers["passed"] and peers["accounted"], "client receipts")
    pairs = {(item["instance_id"],item["player_id"]) for item in peers["clients"]}
    check(pairs=={(world,f"p{i}") for world in ("island-a","island-b") for i in range(8)}, "client set")
    for item in peers["clients"]:
        check(item["complete"] and item["last_tick"]==27000 and item["frames"]+item["skipped"]==9000,
              "receipt coverage")
    warmup = summarize(server["warmup"],5400)
    rounds = [summarize(r,7200) for r in server["rounds"]]
    check(sum(r["packets"] for r in [warmup,*rounds])==144000==peers["frames"]+peers["skipped"],
          "packet accounting")
    check(sum(r["coalesced"] for r in [warmup,*rounds])==peers["skipped"], "skipped receipts")
    observer = base/"server-observer"
    activity = json.loads((observer/"observer.json").read_bytes())
    samples = [json.loads(line) for line in (observer/"samples.jsonl").read_bytes().splitlines()]
    check(len(samples)==activity["samples"] and activity["exit_code"]==0, "observer")
    inputs = input_summary(run)
    return dict(scope=run["scope"], inputs=inputs, qualifies_as_S1=False, release_id=index["release_id"],
                raw_sha256=sha256(source.read_bytes()).hexdigest(), timer=server["timer"], config=config,
                received=peers["frames"], skipped=peers["skipped"], received_bytes=peers["down_bytes"],
                peak_process_bytes=server["peak_process_bytes"], host_cpu_median_pct=median(s["cpu_pct"] for s in samples),
                observed_build_samples=sum(bool(s["builders"]) for s in samples),
                warmup=warmup, rounds=rounds, all_local_limits_met=(
                    inputs["verified_client_inputs"] and peers["skipped"]==0
                    and all(r["within_p99_budget"] for r in rounds)))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--build", type=Path, default=Path(".runtime/headless20/win"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples", type=Path, help="Write a new chronological JSONL file including warmup")
    args = parser.parse_args()
    summary = assess(args.candidate.resolve(), args.build.resolve())
    if args.samples:
        export_samples(args.candidate/"server-27000.json", args.samples)
    args.output.write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(json.dumps({k:summary[k] for k in ("received","skipped","all_local_limits_met")}))
    for i,r in enumerate(summary["rounds"],1):
        print(i,r["metrics"]["combined"],r["over_budget_before_dispatch"])
