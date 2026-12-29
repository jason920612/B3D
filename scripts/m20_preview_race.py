"""M20-A06. Two independent processes compete only inside a disposable preview workspace."""
import argparse
from contextlib import closing
import json
import multiprocessing
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
import time


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import B3DError, game, m20, store
from scripts.m20_candidate import call
from scripts.m20_readiness import copy_bundle
from scripts.m20_session_lock import Authority, SYSTEM, need


# Same world set, three independently pinned manifests. Never ingest a workspace or a channel database.
PINS = {
    "seawall": "81592be0e646a88ec3e1963ac6c67ff9cbfc9fa12f13b76259c32cbaad2c90ed",
    "harborlight": "e7f6848e8286a0a2548730e91dbe005a39bdb0e25089251f1b95720963c476a0",
    "headland": "870ed54fff31b757278d792ed52e11ee74002c94a1f662c24cae5b5806c35977",
}
EVENT = ("generation", "previous", "release_id", "channel", "operation", "targets", "branch",
         "existing_sessions", "save_migration", "report_digest", "time")


def prepare(base, ws, name):
    source = ROOT/".runtime/m20"/name
    folder = base/("qa-" + name)
    manifest = ROOT/"docs/game"/("M20_" + name.upper() + ".json")
    index, _, qa = copy_bundle(source, folder, manifest, PINS[name])
    rid = index["release_id"]
    need(qa["complete"] and qa["pinned"] and index["targets"] == ["coast"], "QA or world scope")
    dest = game.data_root(ws, "main")/"release"/rid
    need(dest.resolve().is_relative_to(ws), "non-private release path")
    shutil.copytree(folder/"packages", dest)
    report = call(ws, "verify", dict(release_id=rid, evidence_dir=str(folder),
                                      evidence_manifest_sha256=PINS[name]))["report"]
    need(report["preview"] is True and report["stable"] is False and len(report["items"]) == 8
         and all(row["machine"] == "local" for row in report["items"]), "local preview verification")
    return dict(release_id=rid, index_sha256=qa["index_sha256"], manifest_sha256=PINS[name],
                simulation_digest=index["compatibility"]["network"]["simulation_digest"],
                local_cells=8, preview=True, stable=False, report_digest=m20.digest(report))


def event(row):
    need(row["channel"] == "preview" and row["operation"] == "promote" and row["targets"] == ["coast"]
         and row["existing_sessions"] == "unchanged", "event scope")
    return {key: row[key] for key in EVENT}


def jobs(ws):
    path = game.data_root(ws, "main")/"jobs.sqlite3"
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        return {key: dict(task_id=task, status=status) for key, task, status in
                db.execute("SELECT idem,task_id,status FROM jobs WHERE idem LIKE 'a06-%' ORDER BY idem")}


def attempt(ws, params, key, barrier, out):
    # Spawned afresh, including for duplicate and stale requests. No parent cache is inherited.
    need(params["channel"] == "preview" and params["expected_generation"] == 1, "preview only")
    row = dict(pid=os.getpid(), key=key, parameters=params, waiting_ns=time.monotonic_ns())
    barrier.wait(timeout=90)
    row["started_ns"] = time.monotonic_ns()
    try:
        reply = call(ws, "promote", params, key)
        row.update(event=event(reply["event"]), response_sha256=m20.digest(reply))
    except B3DError as exc:
        need(exc.code == "REVISION_CONFLICT", exc.code)
        row.update(error=exc.code, current=event(exc.details["current"]))
    row["finished_ns"] = time.monotonic_ns()
    out.send(row)
    out.close()


def cohort(ws, requests):
    ctx = multiprocessing.get_context("spawn")
    barrier = ctx.Barrier(len(requests) + 1)
    children, outputs = [], []
    try:
        for params, key in requests:
            recv, send = ctx.Pipe(duplex=False)
            child = ctx.Process(target=attempt, args=(ws, params, key, barrier, send))
            child.start()
            send.close()
            children.append(child)
            outputs.append(recv)
        barrier.wait(timeout=90)
        for child in children:
            child.join(180)
            need(child.exitcode == 0, "worker failed")
        rows = [pipe.recv() for pipe in outputs]
        need([c.pid for c in children] == [r["pid"] for r in rows], "process identity")
        return rows
    finally:
        for child in children:
            if child.is_alive():
                child.terminate()
                child.join(15)
        for pipe in outputs:
            pipe.close()


def exercise(base):
    ws = base/"workspace"
    store.init(ws, "a06-private")
    releases = {name:prepare(base, ws, name) for name in PINS}
    need(len({row["simulation_digest"] for row in releases.values()}) == 3, "distinct simulations")
    initial = releases["seawall"]["release_id"]
    first = event(call(ws, "promote", dict(channel="preview", release_id=initial,
                  expected_generation=0, expected_release_id=None), "a06-initial")["event"])

    def history():
        return [event(e) for e in call(ws, "inspect", {"release_id":initial})["channels"]]

    need(first["generation"] == 1 and first["release_id"] == initial and history() == [first], "baseline")
    private = dict(commands=[], groups={})
    groups = {name:Authority(base, name, base/("qa-"+name)/"packages/index.json", row["index_sha256"], private)
              for name, row in releases.items()}
    old = groups["seawall"]
    active = None
    snapshots = []

    def observe(stage, tick):
        lock = old.lock("running")
        state, idle = old.snapshot(tick)
        snapshots.append(dict(stage=stage, tick=tick, lock=lock, state_sha256=m20.digest(state),
                              control_sha256=m20.digest(idle),
                              epoch_sha256=m20.digest(old.session["authority_epoch"]),
                              connection_sha256=m20.digest(old.session["connection_id"])))

    names = ("harborlight", "headland")
    requests = [(dict(channel="preview", release_id=releases[n]["release_id"],
                      expected_generation=1, expected_release_id=initial), "a06-"+n) for n in names]
    try:
        old.start(groups["headland"])
        old.advance(1)
        observe("before_race", 1)
        rows = cohort(ws, requests)
        overlap = min(r["finished_ns"] for r in rows) - max(r["started_ns"] for r in rows)
        need(overlap > 0 and rows[0]["pid"] != rows[1]["pid"] and
             max(r["waiting_ns"] for r in rows) <= min(r["started_ns"] for r in rows), "concurrent dispatch")
        winner, = [i for i,r in enumerate(rows) if "event" in r]
        selected, lost = rows[winner], rows[1-winner]
        second = selected["event"]
        need(second["generation"] == 2 and second["previous"] == initial
             and second["release_id"] == requests[winner][0]["release_id"]
             and second["report_digest"] == releases[names[winner]]["report_digest"]
             and lost["error"] == "REVISION_CONFLICT" and lost["current"] == second, "race outcome")
        committed = history()
        need(committed == [first, second], "commit count")
        observed = jobs(ws)
        observe("after_commit", 1)
        need(snapshots[0]["state_sha256"] == snapshots[1]["state_sha256"], "state changed on promotion")
        old.advance(2)
        replay, = cohort(ws, [requests[winner]])
        need(replay["response_sha256"] == selected["response_sha256"] and replay["event"] == second
             and jobs(ws) == observed and history() == committed, "non-idempotent replay")
        stale, = cohort(ws, [(requests[1-winner][0], "a06-stale")])
        need(stale["error"] == "REVISION_CONFLICT" and stale["current"] == second
             and history() == committed, "stale generation")
        observe("after_replay_and_stale", 2)
        active = groups[names[winner]]
        active.start(old)
        active.advance(1)
        need(active.session["authority_epoch"] != old.session["authority_epoch"], "shared epoch")
        wrong = old.net("join", peer=active, caller="other", player_id="other", role="player",
                        handshake=active.lock_contract, error="REVISION_CONFLICT")
        need("simulation_digest" in wrong["details"]["differences"], "incompatible version accepted")
        old.advance(3)
        observe("old_session_continues", 3)
        for key in ("lock", "epoch_sha256", "connection_sha256", "control_sha256"):
            need(all(s[key] == snapshots[0][key] for s in snapshots), "session changed: "+key)
        need(history() == committed, "unexpected extra publication")
        final_jobs = jobs(ws)
        need(set(observed) == {"a06-initial", "a06-harborlight", "a06-headland"}
             and set(final_jobs) - set(observed) == {"a06-stale"}, "unexpected task count")
        return dict(schema="b3d.preview-race.1", platform=SYSTEM, channel="preview", targets=["coast"],
                    scope="temporary_local_preview_only", releases=releases, coordinator_pid=os.getpid(),
                    before=[first], contenders=rows, overlap_ns=overlap, winner=names[winner],
                    after_commit=committed, tasks_after_commit=observed, replay=replay, stale=stale,
                    tasks_final=final_jobs, final=history(), old_session=snapshots,
                    rejected_join=wrong["code"], new_session=active.lock("running"),
                    new_epoch_sha256=m20.digest(active.session["authority_epoch"]))
    finally:
        try:
            if active:
                active.stop()
        finally:
            old.stop()


def check(data):
    """Check portable observations only. This cannot replace the original two-process run."""
    need(data["schema"] == "b3d.preview-race.1" and data["passed"] is True
         and data["platform"] in ("windows-x64", "linux-x64") and data["temporary_workspace_removed"] is True
         and data["scope"] == "temporary_local_preview_only" and data["channel"] == "preview", "scope")
    releases = data["releases"]
    need(set(releases) == set(PINS), "candidates")
    for name, pin in PINS.items():
        raw = (ROOT/"docs/game"/("M20_"+name.upper()+".json")).read_bytes()
        qa = json.loads(raw)
        item = releases[name]
        need(m20.digest(raw) == item["manifest_sha256"] == pin and qa["release_id"] == item["release_id"]
             and qa["evidence_sha256"]["packages/index.json"] == item["index_sha256"]
             and item["local_cells"] == 8 and item["preview"] is True and item["stable"] is False,
             "pinned candidate")
    old = releases["seawall"]
    before, = data["before"]
    first, second = data["after_commit"]
    need(first == before and first["generation"] == 1 and first["previous"] is None
         and first["release_id"] == old["release_id"] and first["report_digest"] == old["report_digest"]
         and second["generation"] == 2 and second["previous"] == first["release_id"]
         and data["final"] == [first, second], "event lineage")
    for row in (first, second):
        event(row)
    rows = data["contenders"]
    need(len(rows) == 2 and len({data["coordinator_pid"], rows[0]["pid"], rows[1]["pid"]}) == 3,
         "process identity")
    need(max(r["waiting_ns"] for r in rows) <= min(r["started_ns"] for r in rows)
         and min(r["finished_ns"] for r in rows) - max(r["started_ns"] for r in rows) == data["overlap_ns"] > 0,
         "nonoverlapping processes")
    for name, row in zip(("harborlight", "headland"), rows):
        need(row["key"] == "a06-"+name and row["parameters"] == dict(channel="preview", expected_generation=1,
             expected_release_id=old["release_id"], release_id=releases[name]["release_id"]), "competing request")
    win, = [r for r in rows if "event" in r]
    lost, = [r for r in rows if "error" in r]
    replay, stale = data["replay"], data["stale"]
    candidate = releases[data["winner"]]
    need(win["event"] == second and second["release_id"] == win["parameters"]["release_id"]
         == candidate["release_id"] and second["report_digest"] == candidate["report_digest"], "winner")
    need(all(win[k] == replay[k] for k in ("parameters", "key", "response_sha256", "event"))
         and stale["parameters"] == lost["parameters"] and stale["key"] == "a06-stale"
         and all(r["error"] == "REVISION_CONFLICT" and r["current"] == second for r in (stale, lost))
         and max(r["finished_ns"] for r in rows) <= replay["started_ns"] <= replay["finished_ns"]
         <= stale["started_ns"] <= stale["finished_ns"], "replay and stale")
    jobs_before, jobs_after = data["tasks_after_commit"], data["tasks_final"]
    need(set(jobs_before) == {"a06-initial", win["key"], lost["key"]}
         and jobs_before == {k:v for k,v in jobs_after.items() if k != stale["key"]}
         and len({r["task_id"] for r in jobs_after.values()}) == 4
         and all(jobs_after[r["key"]]["status"] == "failed" for r in (lost, stale))
         and jobs_before[win["key"]]["status"] == "succeeded", "task identities")
    snaps, new = data["old_session"], data["new_session"]
    need([r["tick"] for r in snaps] == [1, 1, 2, 3] and snaps[0]["state_sha256"] == snaps[1]["state_sha256"]
         and snaps[0]["lock"]["release_id"] == old["release_id"] and snaps[0]["lock"]["generation"] == 1
         and all(all(r[k] == snaps[0][k] for r in snaps)
                 for k in ("lock", "epoch_sha256", "connection_sha256", "control_sha256"))
         and new["release_id"] == second["release_id"] and new["pid"] != snaps[0]["lock"]["pid"]
         and new["server_sha256"] != snaps[0]["lock"]["server_sha256"]
         and data["new_epoch_sha256"] != snaps[0]["epoch_sha256"]
         and data["rejected_join"] == "REVISION_CONFLICT", "active session")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New output, or existing report for --check")
    parser.add_argument("--check", metavar="SHA256", help="Only check the pinned report; run no processes")
    args = parser.parse_args()
    if args.check:
        raw = args.output.read_bytes()
        need(m20.digest(raw) == args.check, "report pin")
        check(json.loads(raw))
        print("Recorded observations consistent")
        return
    need(not args.output.exists(), "new output required")
    with TemporaryDirectory(prefix="b3d-a06-") as directory:
        base = Path(directory).resolve()
        result = exercise(base)
    need(not base.exists(), "private workspace still present")
    result.update(temporary_workspace_removed=True, passed=True)
    check(result)
    with args.output.open("x", encoding="utf8", newline="\n") as out:
        json.dump(result, out, indent=2, ensure_ascii=False)
        out.write("\n")
    print(SYSTEM, result["winner"], result["overlap_ns"], "ns overlap")


if __name__ == "__main__":
    main()
