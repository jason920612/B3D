"""以原封專服驗收跨群組派送、續跑、程序競爭與中斷重送。"""
from __future__ import annotations

import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import m20_handover as handover


def require(ok, label):
    if not ok:
        raise ValueError(label)


def digest(blob):
    return sha256(blob).hexdigest()


def checkpoint_ticks(data):
    worlds = json.loads(data)["state"]["worlds"]
    require(worlds and all(w["active"] is False for w in worlds.values()), "live authority in snapshot")
    return {name: row["tick"] for name, row in worlds.items()}


def verify_db(root, expected, size=32):
    """獨立比對逐世界進度及專服實際寫入的檢查點，不經派送程式。"""
    uri = (root / "fleet.db").as_uri() + "?mode=ro"
    groups = {}
    for ordinal, (target, tick) in enumerate(expected.items()):
        groups.setdefault(ordinal // size, {})[target] = tick
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("BEGIN")
        rows = list(db.execute("SELECT target,gid,tick FROM worlds ORDER BY ordinal"))
        require(rows == [(k, i // size, v) for i, (k, v) in enumerate(expected.items())],
                "world order, ownership or progress differs")
        snapshots = dict(db.execute("SELECT gid,checkpoint FROM shards"))
        require(groups.keys() == snapshots.keys(), "group membership differs")
        for gid, blob in snapshots.items():
            if blob is None:
                require(not any(groups[gid].values()), f"missing checkpoint for group {gid}")
            else:
                require(checkpoint_ticks(blob) == groups[gid], f"snapshot differs for group {gid}")
    return [digest(snapshots[g]) if snapshots[g] is not None else None for g in sorted(groups)]


def interrupt(signal, argv):
    """Before SQLite publication the temporary authority has already shut down."""
    from b3d import m20_fleet as fleet
    original = fleet.publish

    def intercept(db, key, group, checkpoint, ticks):
        observed = checkpoint_ticks(checkpoint)
        require(observed == ticks and group == 2, "unexpected unpublished group")
        tmp = signal.with_suffix(".tmp")
        tmp.write_text(json.dumps({"ticks": observed, "sha256": digest(checkpoint)}), encoding="utf8")
        tmp.replace(signal)
        # Wait for the competing CLI to return before exiting this controller.
        deadline = time.monotonic() + 120
        while not signal.with_suffix(".release").exists() and time.monotonic() < deadline:
            time.sleep(.05)
        if key == "live-cancel":
            return original(db, key, group, checkpoint, ticks)
        os._exit(91)

    fleet.publish = intercept
    sys.argv = [sys.argv[0], *argv]
    return fleet.main()


def observe(marker, argv):
    """Rendezvous after native start to distinguish real overlap from serial batches."""
    from b3d import m20_fleet as fleet
    start_gate = threading.Barrier(2, timeout=60)
    checked = threading.Barrier(2, timeout=60)
    lock = threading.Lock()
    root = marker.parent / "test"
    original = fleet.call
    observations = {}

    def observed(package, verb, names, **params):
        answer = original(package, verb, names, **params)
        if verb == "start":
            gid = int(Path(package["data"]).name.removeprefix("slot-"))
            if gid != 2:
                start_gate.wait()
            with lock:
                live = [g for g in range(3)
                        if not handover.offline({"data": str(root / f"slot-{g}")})]
                require(gid in live and len(live) <= 2, "authority capacity")
                observations[gid] = {"live_groups": live, "worlds": len(names)}
            if gid != 2:
                checked.wait()
        return answer

    fleet.call = observed
    status = fleet.main(argv)
    marker.write_text(json.dumps(observations), encoding="utf8")
    return status


class Exercise:
    def __init__(self, root, release):
        self.root = root
        self.release = release
        self.calls = []
        self.base = [sys.executable, "-B", "-m", "b3d.m20_fleet", "--root", str(root)]

    def call(self, *args, error=None, payload=None):
        child = subprocess.run([*self.base, *args], cwd=ROOT, capture_output=True, timeout=300, input=payload)
        if not child.stdout:
            raise RuntimeError(child.stderr.decode("utf8", "replace")[-1200:])
        reply = json.loads(child.stdout)
        self.calls.append({"operation": args[0], "exit": child.returncode,
                           "code": reply.get("error", {}).get("code"), "sha256": digest(child.stdout)})
        if error:
            require(not reply["success"] and reply["error"]["code"] == error and
                    child.returncode == handover.EXIT.get(error, 7), (args, reply))
            return reply["error"].get("details", {})
        require(reply["success"] and child.returncode == 0, (args, reply))
        return reply["result"]

    def pages(self, expected, key=None):
        seen, cursors = [], []
        cursor = 0
        while cursor is not None:
            require(cursor not in cursors and len(cursors) < len(expected), "pagination loop")
            cursors.append(cursor)
            page = self.call("inspect", "--limit", "13", "--cursor", str(cursor),
                             *(["--key", key] if key else []))
            require(page["release_id"] == self.release and 0 < len(page["items"]) <= 13, "wrong page")
            seen.extend(page["items"])
            cursor = page["next_cursor"]
        require([(r["target"], r["group"], r["tick"]) for r in seen] ==
                [(k, i // 32, v) for i, (k, v) in enumerate(expected.items())], "page order or progress")
        return seen

    def race(self, args, expected, cancel=False):
        signal = self.root.parent / ("cancel.json" if cancel else "unpublished.json")
        command = [sys.executable, "-B", str(Path(__file__).resolve()), "--interrupt",
                   str(signal), "--root", str(self.root), *args]
        with subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as owner:
            try:
                deadline = time.monotonic() + 120
                while not signal.exists():
                    require(owner.poll() is None, "owner exited before publication")
                    require(time.monotonic() < deadline, "owner did not reach publication")
                    time.sleep(.05)
                staged = json.loads(signal.read_bytes())
                require(staged["ticks"] == {"world-64": expected["world-64"] + 4}, "staged tick")
                if cancel:
                    accepted = self.call("cancel", "--key", "live-cancel", "--expected-release-id", self.release)
                    require(accepted["cancelled"] == 1, "late cancel was not recorded")
                else:
                    self.call(*args, error="WAIT_TIMEOUT")
                require(owner.poll() is None, "writers did not overlap")
            finally:
                signal.with_suffix(".release").touch()
                stdout, stderr = owner.communicate(timeout=120)
        if cancel:
            require(owner.returncode == 0, (stdout, stderr))
            result = json.loads(stdout)["result"]
            require(result["status"] == "cancelled" and result["succeeded"] == 0 and result["cancelled"] == 1,
                    "worker published after cancellation")
        else:
            require(owner.returncode == 91, "owner exited outside injection")
        return staged

    def parallel(self, expected):
        marker = self.root.parent / "parallel.json"
        command = [sys.executable, "-B", str(Path(__file__).resolve()), "--observe",
                   str(marker), "--root", str(self.root), "run", "--key", "overlap",
                   "--ticks", "1", "--expected-release-id", self.release]
        child = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=300)
        require(child.returncode == 0, ("parallel run", child.stderr[-512:], child.stdout[-512:]))
        reply = json.loads(child.stdout)
        require(reply["success"] and reply["result"]["succeeded"] == 65, "parallel result")
        observed = json.loads(marker.read_bytes())
        require([observed[str(i)]["worlds"] for i in range(3)] == [32, 32, 1], "authority sizing")
        require(all(observed[str(i)]["live_groups"] == [0, 1] for i in range(2)), "no live overlap")
        for name in expected:
            expected[name] += 1
        verify_db(self.root, expected)
        require(all(handover.offline({"data": str(self.root / f"slot-{g}")}) for g in range(3)),
                "authority left active")
        return observed

    def cancel(self, index, pin):
        init = self.call("init", "--index", str(index), "--index-sha256", pin, "--workers", "1",
                         "--group-size", "2", "--stdin", payload=b'"west"\n"east"\n"west"\n"north"\n')
        require(init["worlds"] == 3 and init["groups"] == 2, "stdin deduplication")
        args = ["run", "--key", "slice", "--target", "west", "--target", "north", "--ticks", "5",
                "--expected-release-id", self.release]
        partial = self.call(*args, "--max-groups", "1")
        require(partial["succeeded"] == 1 and partial["pending"] == 1, "slice count")
        ticks = dict(west=5, east=0, north=0)
        paused = verify_db(self.root, ticks, 2)
        result = self.call("cancel", "--key", "slice", "--expected-release-id", self.release)
        require(result["cancelled"] == 1 and result["succeeded"] == 1, "cancellation")
        replay = self.call(*args)
        require(replay["cancelled"] == 1 and replay["dispatched_groups"] == 0, "cancelled replay")
        require(verify_db(self.root, ticks, 2) == paused, "cancelled job republished")
        return dict(ticks=ticks, cancelled=result["cancelled"], calls=self.calls)

    def run(self, index, pin):
        expected = {f"world-{i}": 0 for i in range(65)}
        init = self.call("init", "--count", "65", "--workers", "2", "--index",
                         str(index), "--index-sha256", pin)
        require((init["release_id"], init["worlds"], init["groups"], init["workers"]) ==
                (self.release, 65, 3, 2), "bad initialization")
        verify_db(self.root, expected)
        args = ["run", "--key", "fleet-all", "--ticks", "2", "--expected-release-id", self.release]
        self.call(*args[:-1], "0"*64, error="REVISION_CONFLICT")
        self.call(*args, "--target", "world-65", error="NOT_FOUND")
        first = self.call(*args, "--max-groups", "1")
        require((first["succeeded"], first["pending"]) == (32, 33), "batch bound")
        expected.update({f"world-{i}": 2 for i in range(32)})
        before = verify_db(self.root, expected)
        with handover.exclusive(self.root/"group-1.lock"):
            partial = self.call(*args, error="PARTIAL")
        require((partial["succeeded"], partial["failed"], partial["pending"]) == (33, 32, 0), "partial count")
        expected["world-64"] = 2
        after = verify_db(self.root, expected)
        require(before[0:2] == after[0:2], "failed or previously successful group changed")
        details = self.pages(expected, "fleet-all")
        for item in details:
            if item["group"] == 1:
                require(item["status"] == "failed" and item["error"]["code"] == "WAIT_TIMEOUT", "failure isolation")
            else:
                require(item["status"] == "succeeded", "incorrect completed group")
        self.call(*args[:3], "--ticks", "3", *args[5:], error="IDEMPOTENCY_CONFLICT")
        self.call("run", "--key", "conflict", "--ticks", "1", "--expected-release-id", self.release,
                  "--target", "world-32", error="REVISION_CONFLICT")
        done = self.call(*args)
        require(done["status"] == "succeeded" and done["succeeded"] == 65, "resume")
        expected = dict.fromkeys(expected, 2)
        resumed = verify_db(self.root, expected)
        require(resumed[0] == after[0] and resumed[2] == after[2], "resume rewrote good groups")
        self.call(*args)
        require(verify_db(self.root, expected) == resumed, "replay rewrote a checkpoint")
        single = ["run", "--key", "last", "--target", "world-64", "--ticks", "4",
                  "--expected-release-id", self.release]
        staged = self.race(single, expected)
        require(verify_db(self.root, expected) == resumed, "unpublished checkpoint became visible")
        self.call(*single)
        expected["world-64"] = 6
        recovered = verify_db(self.root, expected)
        require(recovered[:2] == resumed[:2], "recovery leaked between groups")
        self.call(*single)
        require(verify_db(self.root, expected) == recovered, "second replay changed ticks")
        single[2] = "live-cancel"
        cancelled = self.race(single, expected, cancel=True)
        require(verify_db(self.root, expected) == recovered, "late publication after cancellation")
        pages = self.pages(expected)
        require(all(x["status"] == "ready" for x in pages), "world not ready")
        parallel = self.parallel(expected)
        return dict(groups=[32, 32, 1], workers=2, page_limit=13, init_ticks=0, staged=staged, overlap=parallel,
                    first=before, partial=after, resumed=resumed, recovered=recovered, live_cancel=cancelled,
                    partial_worlds=details, final_ticks=expected, calls=self.calls,
                    interrupted_controller_exit=91, authority_state="inactive")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    index = options.index.resolve(strict=True)
    raw = index.read_bytes()
    require(digest(raw) == options.sha256 and not options.output.exists(), "pin or output")
    release = json.loads(raw)
    platform = "windows-x64" if os.name == "nt" else "linux-x64"
    package, = [row for row in release["packages"] if row["platform"] == platform and row["product"] == "server"]
    require(digest((index.parent/package["filename"]).read_bytes()) == package["artifact_id"], "package pin")
    cli = ROOT/"b3d/m20_fleet.py"
    version = digest(cli.read_bytes())
    with tempfile.TemporaryDirectory(prefix="b3d-fleet-") as tmp:
        report = Exercise(Path(tmp).resolve()/"test", release["release_id"]).run(index, options.sha256)
        report["subset"] = Exercise(Path(tmp).resolve()/"subset", release["release_id"]).cancel(index, options.sha256)
    require(version == digest(cli.read_bytes()), "CLI changed during run")
    report.update(release_id=release["release_id"], platform=platform, index_sha256=options.sha256,
                  server_sha256=package["artifact_id"], cli_sha256=version)
    with options.output.open("x", encoding="utf8", newline="\n") as out:
        print(json.dumps(report, indent=2), file=out)
    print(platform, len(report["final_ticks"]), len(report["calls"]), digest(options.output.read_bytes()))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--interrupt"]:
        raise SystemExit(interrupt(Path(sys.argv[2]), sys.argv[3:]))
    if sys.argv[1:2] == ["--observe"]:
        raise SystemExit(observe(Path(sys.argv[2]), sys.argv[3:]))
    main()
