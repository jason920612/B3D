"""Build and inspect local M20 packages in a fresh workspace."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import sys
import tarfile
from uuid import uuid4
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import B3DError, game, store
from b3d.cli import validate
from b3d.game_commands_m20 import PRODUCTS, PLATFORMS
from b3d.m20 import file_digest


def write(path, body):
    path.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")


def call(ws, op, params, key=None, *, targets=("coast",)):
    req = dict(operation="game.release."+op, protocol="1.0", request_id=uuid4().hex,
               workspace=str(ws), branch="main", targets=list(targets), parameters=params,
               options={} if op=="inspect" else {"idempotency_key":key or uuid4().hex})
    validate(req)
    return game.dispatch(ws, req)


def candidate(ws, params, *, targets=("coast",)):
    plan = call(ws, "plan", params, targets=targets)
    if not plan["plan"]["can_build"]:
        raise RuntimeError(plan["plan"]["missing"])
    build = call(ws, "build", {"plan_id":plan["plan_id"]}, targets=targets)
    release = {"release_id":build["release_id"]}
    verify = call(ws, "verify", release, targets=targets)
    state = call(ws, "inspect", release, targets=targets)
    assert verify["report"]["preview"] and not verify["report"]["stable"]
    assert state["index"]["release_id"] == build["release_id"]
    return build, state


def channels(ws, params, first, *, targets=("coast",)):
    # Concurrent preview commits on different task IDs. Neither can publish externally.
    second, _ = candidate(ws, dict(params, notes="alternate"), targets=targets)
    def switch(release, key, generation=0, previous=None, op="promote", channel="preview"):
        try:
            return call(ws, op, dict(channel=channel,release_id=release["release_id"],
                        expected_generation=generation,expected_release_id=previous),key,targets=targets)
        except B3DError as exc:
            return {"error":exc.code, "details":exc.details}
    contenders = [(first, "a"), (second, "b")]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda args:switch(*args), contenders))
    assert sum("event" in row for row in results)==1, results
    n = next(i for i,r in enumerate(results) if "event" in r)
    winner, key = contenders[n]
    other = contenders[1-n][0]
    assert results[1-n]["error"] == "REVISION_CONFLICT", results
    replay = switch(winner,key)
    assert replay == results[n]
    stale = switch(other,"stale")
    assert stale["error"] == "REVISION_CONFLICT"
    promoted = switch(other,"advance",1,winner["release_id"])
    rollback = switch(winner,"restore",2,other["release_id"],"rollback")
    assert promoted["event"]["generation"]==2 and rollback["event"]["generation"]==3
    denied = switch(other,"stable",channel="stable")
    assert denied["error"]=="PERMISSION_DENIED"
    # Corrupt only a disposable second archive, and restore the exact bytes afterwards.
    extra = Path(second["index_path"])
    payload = extra.parent/json.loads(extra.read_bytes())["packages"][0]["filename"]
    original = payload.read_bytes()
    try:
        payload.write_bytes(original[:-1]+bytes([original[-1]^1]))
        try:
            call(ws,"verify",{"release_id":second["release_id"]},targets=targets)
            raise AssertionError("corruption accepted")
        except B3DError as exc:
            assert exc.code=="EXECUTION_FAILED"
            tamper = exc.details
    finally:
        payload.write_bytes(original)
    blocked = switch(second,"tamper",3,winner["release_id"])
    assert blocked["error"]=="EXECUTION_FAILED"
    events = call(ws,"inspect",{"release_id":winner["release_id"]},targets=targets)["channels"]
    assert len(events)==3 and all(event["targets"] == sorted(targets) for event in events)
    return dict(results=results,replay=replay,stale=stale,events=events,
                denied=denied,tamper=tamper,blocked=blocked)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    for platform in PLATFORMS:
        parser.add_argument("--"+platform, type=Path)
    parser.add_argument("--products",nargs="+",choices=PRODUCTS,default=PRODUCTS)
    parser.add_argument("--channels",action="store_true")
    parser.add_argument("--causeway-source", type=Path, help="從快照編譯 lamp 和 gate，保留內建 coast 入口")
    args = parser.parse_args()
    dirs = {p:str(getattr(args,p.replace("-","_")).resolve()) for p in PLATFORMS
            if getattr(args,p.replace("-","_"))}
    if not dirs:
        parser.error("choose a platform")
    out = args.output.resolve()
    out.mkdir(parents=True)
    ws = out/"workspace"
    store.init(ws, "release")
    params = dict(platforms=list(dirs),products=list(args.products),build_dirs=dirs)
    targets = ["coast"]
    if args.causeway_source:
        from m20_causeway_worlds import compile_worlds
        cooked = compile_worlds(ws, args.causeway_source.resolve(strict=True))
        if set(cooked) != {"lamp", "gate"}:
            raise ValueError("unexpected optional worlds")
        targets.extend(sorted(cooked))
        params["entry_world_id"] = "coast"
    build, state = candidate(ws,params,targets=targets)
    if args.causeway_source:
        data = state["index"]
        if (data["targets"] != targets or data["entry_world_id"] != "coast"
                or data["worlds"]["coast"]["source"] != "embedded"
                or any(data["worlds"][key] != row for key, row in cooked.items())):
            raise ValueError("compiled worlds differ from release")
    index = Path(build["index_path"])
    dest = out/"packages"
    shutil.copytree(index.parent,dest)
    write(out/"verify.json",state)
    write(out/"input.json",params)
    print(json.dumps({"release_id":build["release_id"],"index_sha256":file_digest(index),
                      "path":str(dest)},ensure_ascii=True),flush=True)
    for row in state["index"]["packages"]:
        archive = dest/row["filename"]
        assert file_digest(archive)==row["artifact_id"]
        stage = out/"離線 測試"/row["platform"]/row["product"]
        stage.mkdir(parents=True)
        if archive.suffix==".zip":
            with zipfile.ZipFile(archive) as package:
                package.extractall(stage)
        else:
            with tarfile.open(archive) as package:
                package.extractall(stage,filter="data")
    if args.channels:
        write(out/"channels.json",channels(ws,params,build,targets=targets))


if __name__=="__main__":
    main()
