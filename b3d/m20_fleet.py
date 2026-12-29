"""本機多群組專服。只在受管理的私人批次工作區內推進世界。"""
import argparse
from concurrent.futures import ThreadPoolExecutor, FIRST_COMPLETED, wait
from contextlib import ExitStack, closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
from uuid import uuid4

from . import m20_handover as service
from .m20_handover import Failure, check, exclusive
from .m20_server_package import stage


SCHEMA = """
CREATE TABLE metadata (value TEXT NOT NULL);
CREATE TABLE shards (gid INTEGER PRIMARY KEY, checkpoint BLOB, checksum TEXT);
CREATE TABLE worlds (ordinal INTEGER PRIMARY KEY, target TEXT UNIQUE NOT NULL,
                     gid INTEGER NOT NULL, tick INTEGER NOT NULL DEFAULT 0);
CREATE INDEX by_group ON worlds(gid);
CREATE TABLE jobs (id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL);
CREATE TABLE items (id TEXT NOT NULL, ordinal INTEGER NOT NULL, gid INTEGER NOT NULL,
                    tick INTEGER NOT NULL, status TEXT NOT NULL, error TEXT,
                    PRIMARY KEY(id,ordinal));
CREATE INDEX by_job ON items(id,gid);
CREATE INDEX unresolved ON items(gid) WHERE status IN ('queued','failed');
"""
ERRORS = (Failure, ValueError, KeyError, TypeError, OSError, sqlite3.Error, subprocess.SubprocessError)


def valid(ok, reason):
    check(ok, reason, "INVALID_ARGUMENT")


def error(exc):
    if isinstance(exc, Failure):
        return exc.error
    return dict(code="EXECUTION_FAILED", message=str(exc), details={})


def connect(root):
    db = sqlite3.connect((root/"fleet.db").as_uri()+"?mode=rw", uri=True, timeout=15)
    db.row_factory = sqlite3.Row
    return db


def initialize(root, args):
    valid(1 <= args.group_size <= 32 and 1 <= args.workers <= 32, "Invalid group or worker capacity")
    valid(args.count is None or args.count > 0, "Positive world count required")
    check(not (root/"fleet.db").exists(), "Fleet already initialized")
    # Never use user-supplied target names as paths.
    work = root / uuid4().hex
    with ExitStack() as cleanup:
        work.mkdir(mode=0o700)
        if work.parent.resolve() != root or work.resolve() != work:
            raise Failure("PERMISSION_DENIED", "Untrusted staging directory")
        cleanup.callback(shutil.rmtree, work)
        meta = stage_fleet(root, work, args)
        cleanup.pop_all()
        return meta


def stage_fleet(root, work, args):
    try:
        package = stage(args.index.absolute(), args.index_sha256, work/"server")
    except ValueError as exc:
        raise Failure("PERMISSION_DENIED", str(exc)) from exc
    names = (f"world-{i}" for i in range(args.count)) if args.count else (
        json.loads(line.decode("utf8")) for line in sys.stdin.buffer)
    total = 0
    db_path = work / "new.db"
    with closing(sqlite3.connect(db_path)) as db:
        db.executescript(SCHEMA)
        with db:
            for target in names:
                valid(isinstance(target, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}", target),
                      "Invalid world ID")
                gid = total // args.group_size
                row = db.execute("INSERT OR IGNORE INTO worlds(ordinal,target,gid) VALUES (?,?,?)",
                                 (total, target, gid))
                if row.rowcount:
                    if total % args.group_size == 0:
                        db.execute("INSERT INTO shards(gid) VALUES (?)", (gid,))
                    total += 1
            check(total, "No worlds supplied", "EMPTY_TARGET")
            meta = dict(worlds=total, groups=(total+args.group_size-1)//args.group_size, workers=args.workers,
                        group_size=args.group_size, release_id=package["release_id"],
                        index_sha256=package["index_sha256"], server_sha256=package["sha256"])
            db.execute("INSERT INTO metadata VALUES (?)", (json.dumps(dict(meta=meta, package=package)),))
    os.replace(db_path, root/"fleet.db")
    return meta


def submit(db, args):
    valid(1 <= args.ticks <= 3600 and (args.max_groups is None or args.max_groups > 0),
          "Invalid step or dispatch budget")
    selected = sorted(set(args.target)) if args.target else None
    fingerprint = sha256(json.dumps([args.expected_release_id, args.ticks, selected]).encode()).hexdigest()
    prior = db.execute("SELECT fingerprint FROM jobs WHERE id=?", (args.key,)).fetchone()
    if prior:
        check(prior[0] == fingerprint, "Key already bound to another request", "IDEMPOTENCY_CONFLICT")
        return
    with db:
        db.execute("INSERT INTO jobs VALUES (?,?)", (args.key, fingerprint))
        insert = """INSERT INTO items SELECT ?,ordinal,gid,tick,'queued',NULL FROM worlds"""
        if selected is None:
            db.execute(insert, (args.key,))
        else:
            for target in selected:
                check(db.execute(insert+" WHERE target=?", (args.key, target)).rowcount == 1,
                      f"Unknown target {target}", "NOT_FOUND")
        check(not db.execute("""SELECT 1 FROM items a JOIN items b USING(gid)
              WHERE a.id=? AND b.id<>? AND b.status IN ('queued','failed') LIMIT 1""",
              (args.key, args.key)).fetchone(), "Resume or cancel the pending group first")


def call(package, verb, names, **params):
    result = service.native(package, dict(protocol="1.0", request_id=uuid4().hex,
                            operation="game.net."+verb, targets=names, parameters=params))
    rows = {row["instance_id"]: row for row in result["items"]}
    check(sorted(rows) == sorted(names) and len(result["items"]) == len(names), "Incomplete response")
    for row in rows.values():
        if "error" in row:
            info = row["error"]
            raise Failure(info["code"], info["message"], info.get("details"))
    return rows


def advance(root, package, group, checkpoint, before, targets, ticks):
    # Only the database snapshot is authoritative. A killed controller may
    # leave a newer, *uncommitted* checkpoint or a live child on this slot.
    path = root / f"slot-{group}"
    package = dict(package, data=str(path))
    tmp = service.checkpoint(package)
    check(not path.is_symlink() and path.resolve() == path and tmp.resolve() == tmp,
          "Redirected authority slot", "PERMISSION_DENIED")
    names = list(before)
    if not service.offline(package):
        service.halt(package, names)
    tmp.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if checkpoint is not None:
        pending = tmp.with_name(uuid4().hex)
        with pending.open("xb") as out:
            out.write(checkpoint)
        os.replace(pending, tmp)
    elif tmp.exists():
        tmp.unlink()
    try:
        started = call(package, "start", names)
        check(all(r["ready"] and r["handshake"] == package["handshake"] and r["tick"] == before[t]
                  for t,r in started.items()), "Authority baseline mismatch")
        stepped = call(package, "step", targets, ticks=ticks)
        check(all(r["tick"] == before[t]+ticks for t,r in stepped.items()), "Step not committed")
        ended = call(package, "stop", names)
        check(all(r["checkpoint"] for r in ended.values()) and service.offline(package), "Authority still active")
        data, after = service.snapshot(package, names)
        check(after == {name:old + (ticks if name in targets else 0) for name,old in before.items()},
              "Unexpected snapshot tick")
        return data, {t:after[t] for t in targets}
    finally:
        if not service.offline(package):
            service.halt(package, names)


def publish(db, key, group, checkpoint, ticks):
    with db:
        # This transaction serializes publication against cancel. A worker
        # may finish its private native computation after a successful cancel.
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM items WHERE id=? AND gid=? AND status='cancelled'",
                      (key,group)).fetchone():
            return
        db.execute("UPDATE shards SET checkpoint=?,checksum=? WHERE gid=?",
                   (checkpoint, sha256(checkpoint).hexdigest(), group))
        for target, tick in ticks.items():
            db.execute("UPDATE worlds SET tick=? WHERE target=? AND gid=?", (tick, target, group))
            row = db.execute("""UPDATE items SET tick=?,status='succeeded',error=NULL
                WHERE id=? AND gid=? AND ordinal=(SELECT ordinal FROM worlds WHERE target=?)
                AND status IN ('queued','failed')""", (tick,key,group,target))
            check(row.rowcount == 1, "Stale publication")


def process(root, package, key, group, ticks):
    with closing(connect(root)) as db:
        try:
            with exclusive(root/f"group-{group}.lock"):
                saved, checksum = db.execute("SELECT checkpoint,checksum FROM shards WHERE gid=?", (group,)).fetchone()
                check((saved is None and checksum is None) or
                      (saved is not None and sha256(saved).hexdigest() == checksum), "Checkpoint corrupted")
                before = dict(db.execute("SELECT target,tick FROM worlds WHERE gid=? ORDER BY ordinal", (group,)))
                targets = [r[0] for r in db.execute("""SELECT target FROM worlds JOIN items USING(ordinal)
                    WHERE items.id=? AND items.gid=? AND status IN ('queued','failed') ORDER BY ordinal""",
                    (key,group))]
                if not targets:
                    return
                data, after = advance(root, package, group, saved, before, targets, ticks)
                publish(db, key, group, data, after)
        except ERRORS as exc:
            with db:
                db.execute("""UPDATE items SET status='failed',error=? WHERE id=? AND gid=?
                              AND status IN ('queued','failed')""", (json.dumps(error(exc)),key,group))


def dispatch(root, db, state, args):
    submit(db, args)
    maximum = state["meta"]["workers"]
    cursor = -1
    spent = 0
    active = set()
    with ThreadPoolExecutor(maximum) as pool:
        while True:
            limit = maximum-len(active)
            if args.max_groups is not None:
                limit = min(limit, args.max_groups-spent)
            groups = db.execute("""SELECT DISTINCT gid FROM items WHERE id=? AND gid>?
                AND status IN ('queued','failed') ORDER BY gid LIMIT ?""", (args.key,cursor,limit)).fetchall()
            for (group,) in groups:
                active.add(pool.submit(process, root, state["package"], args.key, group, args.ticks))
                cursor = group
                spent += 1
            if not active:
                break
            done, active = wait(active, return_when=FIRST_COMPLETED)
            for future in done:
                future.result()
    return spent


def summary(db, meta, args):
    result = dict(meta)
    if args.key:
        check(db.execute("SELECT 1 FROM jobs WHERE id=?",(args.key,)).fetchone(), "Unknown job", "NOT_FOUND")
        counts = dict(db.execute("SELECT status,count(*) FROM items WHERE id=? GROUP BY status", (args.key,)))
        ok, failed, pending, cancelled = [counts.get(s,0) for s in ("succeeded","failed","queued","cancelled")]
        status = ("succeeded" if ok == sum(counts.values()) else "partial" if ok else
                  "cancelled" if cancelled else "failed" if failed else "queued")
        result.update(key=args.key, status=status, succeeded=ok, failed=failed, pending=pending,
                      cancelled=cancelled, selected=sum(counts.values()))
    if args.action == "inspect":
        valid(args.cursor >= 0 and 1 <= args.limit <= 1024, "Invalid page")
        if args.key:
            rows = db.execute("""SELECT w.ordinal,w.target,w.gid,i.tick,i.status,i.error
                FROM items i JOIN worlds w USING(ordinal) WHERE i.id=? AND i.ordinal>=?
                ORDER BY i.ordinal LIMIT ?""", (args.key,args.cursor,args.limit+1)).fetchall()
        else:
            rows = db.execute("""SELECT ordinal,target,gid,tick,'ready',NULL
                FROM worlds WHERE ordinal>=? ORDER BY ordinal LIMIT ?""",(args.cursor,args.limit+1)).fetchall()
        result["items"] = [dict(target=t, group=g, tick=n, status=s, error=json.loads(e) if e else None)
                           for _,t,g,n,s,e in rows[:args.limit]]
        result["next_cursor"] = rows[-1][0] if len(rows)>args.limit else None
    return result


def execute(root, args):
    if args.action == "init":
        return initialize(root,args)
    if args.key is not None:
        valid(0 < len(args.key) <= 128, "Provide a job key of 1 to 128 characters")
    check((root/"fleet.db").is_file(), "Fleet does not exist", "NOT_FOUND")
    with closing(connect(root)) as db:
        state = json.loads(db.execute("SELECT value FROM metadata").fetchone()[0])
        meta = state["meta"]
        if args.action == "inspect":
            db.execute("BEGIN")
            return summary(db,meta,args)
        check(args.expected_release_id == meta["release_id"], "Unexpected release")
        if args.action == "cancel":
            with db:
                db.execute("""UPDATE items SET status='cancelled',error=NULL WHERE id=?
                              AND status IN ('queued','failed')""",(args.key,))
            return summary(db,meta,args)
        spent = dispatch(root, db, state, args)
        result = summary(db,meta,args)
        result.update(dispatched_groups=spent)
        if result["failed"]:
            raise Failure("PARTIAL" if result["succeeded"] else "EXECUTION_FAILED",
                          "Inspect the job for per-world errors", result)
        return result


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    commands = parser.add_subparsers(dest="action",required=True)
    init = commands.add_parser("init")
    init.add_argument("--index",type=Path,required=True)
    init.add_argument("--index-sha256",required=True)
    source = init.add_mutually_exclusive_group(required=True)
    source.add_argument("--count",type=int)
    source.add_argument("--stdin",action="store_true")
    init.add_argument("--workers",type=int,default=2)
    init.add_argument("--group-size",type=int,default=32)
    for action in ("run","inspect","cancel"):
        cmd = commands.add_parser(action)
        cmd.add_argument("--key",required=action!="inspect")
        if action != "inspect":
            cmd.add_argument("--expected-release-id",required=True)
        if action == "run":
            cmd.add_argument("--ticks",type=int,required=True)
            cmd.add_argument("--max-groups",type=int)
            cmd.add_argument("--target",action="append")
        elif action == "inspect":
            cmd.add_argument("--limit",type=int,default=100)
            cmd.add_argument("--cursor",type=int,default=0)
    return parser.parse_args(argv)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv in (["capabilities"],["schema"],["--capabilities"],["--schema"]):
        print(json.dumps(dict(protocol="1.0",host="local",publication=False,
            commands={"init":["--index","--index-sha256","--count or --stdin","--workers","--group-size"],
                      "run":["--key","--expected-release-id","--ticks","--target","--max-groups"],
                      "inspect":["--key","--cursor","--limit"],"cancel":["--key","--expected-release-id"]},
            max_worlds=None,max_group_size=32,max_workers=32,max_page=1024,max_ticks_per_run=3600,
            persistent_root="--root",target_input="JSON strings, one per line",atomic_scope="group")))
        return 0
    args = arguments(argv)
    try:
        root = args.root.absolute()
        check(root.resolve()==root, "Choose a private local directory", "PERMISSION_DENIED")
        if args.action == "init":
            root.mkdir(parents=True,exist_ok=True,mode=0o700)
        check(root.is_dir(), "Unknown root", "NOT_FOUND")
        if os.name != "nt":
            info = root.stat()
            check(info.st_uid == os.getuid() and not info.st_mode & 0o077,
                  "Fleet root must be private", "PERMISSION_DENIED")
        if args.action in ("inspect", "cancel"):
            result = execute(root,args)
        else:
            with exclusive(root/"fleet.lock"):
                result = execute(root,args)
        response = dict(success=True,result=result)
    except ERRORS as exc:
        response = dict(success=False,error=error(exc))
    print(json.dumps(dict(protocol="1.0",request_id=uuid4().hex,**response)))
    return 0 if response["success"] else service.EXIT.get(response["error"]["code"],7)


if __name__ == "__main__":
    raise SystemExit(main())
