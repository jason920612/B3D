"""M20-A07. Estuary → Inlet, temporary local repositories and native installations only."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from check_m20_causeway_delta import (
    KIT_PIN, PLATFORM, PROJECT, ROLES, SUFFIX, _json, check, command, digest, exercise, inspect,
    installed_files, package, read, repository, unpack, world_inventory,
)
from b3d.m20_stage import stage
from m20_fault import rejected_probe
from m20_update_save_check import exercise as https_exercise

BASE = PROJECT / ".runtime/m20"
KIT = BASE / "delta-portable-5190ee4c/archives"
ESTUARY = "f304167a83b0fd6f7eba3f184fa3959ef401ca0a52ab5a7f69c5ab81342b5674"
SYSTEM = PLATFORM.split("-")[0]
PLAYER = "b3d-player" + SUFFIX
INSTALL = "b3d-install" + SUFFIX


def identity(name, pin):
    path = BASE / name / "packages/index.json"
    check(digest(path) == pin, name + " index")
    data = read(path)
    release = data.pop("release_id")
    check(sha256(_json(data).rstrip(b"\n")).hexdigest() == release and data["entry_world_id"] == "coast"
          and set(data["worlds"]) == {"coast", "gate", "lamp"}, name + " release")
    return dict(id=release, index=pin, entry="coast", worlds=data["worlds"])


def full_download(home, pin):
    args = argparse.Namespace(previous="estuary", current="inlet", previous_index_sha256=ESTUARY,
                              index_sha256=pin, bundle=KIT, bundle_manifest_sha256=KIT_PIN,
                              installer_source="previous", rollback=True)
    report = dict(http={}, commands=[], stopped_before_play=[], outcomes={})
    https_exercise(args, home, report)
    cases = {}
    for label in ("install", "budget", "signature", "interrupted", "retry"):
        row, = [r for r in report["commands"] if r["case"] == label]
        requests = report["http"][label]
        check(requests and all(r["tls"] == "TLSv1.3" for r in requests), "Expected HTTPS")
        error = row["response"].get("error", {})
        files = [r for r in requests if r["path"].startswith("/targets/")]
        cases[label] = dict(exit_code=row["returncode"], error=error.get("code"),
                            target_requests=len(files), tls="TLSv1.3")
        if label == "budget":
            cases[label]["required_bytes"] = error["details"]["required_bytes"]
        if label == "interrupted":
            cases[label]["sent"] = error["details"]["downloaded_bytes"]
        if label == "retry":
            cases[label]["bytes"] = row["response"]["result"]["transfer"]["downloaded_bytes"]
    check(len({v["digest"] for v in report["outcomes"].values()}) == 1 and
          all(v["tick"] == 5207 for v in report["outcomes"].values()), "HTTPS progress diverged")
    return dict(cases=cases, commands=len(report["commands"]), outcomes=report["outcomes"],
                initial=report["initial"], rollback=report["rollback"], installer=report["installer_sha256"],
                bundle=report["package"])


def faults(home, cache, versions, installer, fault_pin):
    """Feed the two verified archives from the portable run to an independent native install root."""
    fault = home / INSTALL
    shutil.copyfile(BASE / "inlet-fault" / (SYSTEM + "-install") / INSTALL, fault)
    fault.chmod(0o755)
    check(digest(fault) == fault_pin, "Untrusted fault build")
    log = dict(commands=[], events=[], fault_sha256=fault_pin, installer_sha256=digest(installer))
    for exe in (installer, fault):
        cap = command(log, exe.name + "-cap", [exe, "capabilities"], home)
        check(cap["test_build"] == (exe == fault) and cap["platform"] == PLATFORM, "Test tool identity")
    params = []
    for v in versions:
        artifact = v["row"]["artifact_id"]
        index = home / (artifact + ".json")
        shutil.copyfile(v["folder"] / "index.json", index)
        params.append(stage(index, v["index"], v["row"], cache / "archives" / artifact,
                            cache / "staged" / artifact))
    prior, desired = params
    old, new = [v["release"] for v in versions]
    desired["expected_release_id"] = old
    target = home / "安裝"
    state = target / ".b3d-install/state.json"
    progress = home / "gate.json"
    saved = None

    def invoke(label, op, data, *, crash=None, error=None, key=None):
        request = dict(protocol="1.0", request_id=label, targets=[str(target)],
                       operation="game.install." + op, parameters=data, options=dict(idempotency_key=key or label))
        before = digest(state) if state.exists() else None
        if crash:
            proc = subprocess.run([fault, "--json"], cwd=home, input=_json(request), capture_output=True,
                                  timeout=240, env=dict(os.environ, B3D_INSTALL_CRASH=crash))
            log["commands"].append(dict(label=label, exit_code=proc.returncode))
            check(proc.returncode == 91 and (before != digest(state)) == (crash == "after_switch"), label)
            result = None
        else:
            reply = command(log, label, [installer, "--json"], home, request,
                            code={None: 0, "RESOURCE_EXHAUSTED": 6, "EXECUTION_FAILED": 7}[error])
            if error:
                check(reply["error"]["code"] == error and digest(state) == before, label)
                result = reply["error"]["details"]["items"][0]["error"]["details"]
            else:
                result, = reply["result"]["items"]
                if op == "inspect" or result.get("replayed"):
                    check(digest(state) == before, "Unexpected pointer rewrite")
        check(saved is None or digest(progress) == saved, "Changed original save")
        return result

    def snapshot(label, version, both, recovery, journal_stage, *, complete=False):
        item = invoke(label + "-inspect", "inspect", {})
        disk = read(state)
        expected = {old, new} if both else {old}
        check(item["current"] == disk["current"] == version and item["recovery"] == recovery and
              set(item["versions"]) == set(disk["versions"]) == expected, label)
        journal = item["journal"][-1]
        check(journal["stage"] == journal_stage, label)
        if recovery == "committed":
            check(disk["transaction"] == journal["transaction"], label)
        elif recovery == "previous_preserved":
            check(disk["transaction"] != journal["transaction"], label)
        verified = {}
        for v in versions:
            rid = v["release"]
            if rid not in expected:
                continue
            meta = item["versions"][rid]
            path = Path(meta["path"]).resolve()
            check(path.is_relative_to(target) and meta["verified"] and
                  meta["trusted_index_sha256"] == v["index"] and
                  digest(path / "manifest.json") == v["row"]["manifest_digest"], label)
            files = installed_files(path, v["row"])
            check(all(digest(path / k) == h for k, h in files.items()), "Installed files changed")
            verified[rid] = dict(manifest_sha256=meta["manifest_digest"], player_sha256=files[PLAYER],
                                 files=len(files))
        check(item["path"] == item["versions"][version]["path"], "Wrong selected path")
        pointer = digest(state)
        exe = Path(item["path"]) / PLAYER
        opts = [] if complete else ["--ticks", "3"]
        played = command(log, label + "-resume", [exe, "--headless", "--json", "--load", progress, *opts],
                         home, code=0 if complete else 1)
        check(played["loaded"] and played["tick"] == (5207 if complete else 303) and
              played["content_world_id"] == "gate" and played["world_revision"] == gate["world_revision"]
              and played["content_sha256"] == gate["content_sha256"] and digest(progress) == saved
              and digest(state) == pointer, label)
        check(played["observation"]["returned"] if complete else played["policy"]["reason"] == "tick_budget",
              "Unexpected recovery checkpoint")
        log["events"].append(dict(case=label, current=version, state_sha256=pointer,
                                  state_transaction=disk["transaction"], recovery=recovery, verified=verified,
                                  journal={k: journal[k] for k in ("transaction", "stage", "operation")},
                                  save_sha256=saved, tick=played["tick"], digest=played["digest"]))
        return disk

    first = invoke("initial", "update", prior)
    exe = Path(first["path"]) / PLAYER
    check(first["current"] == old and digest(exe) == installed_files(exe.parent, versions[0]["row"])[PLAYER],
          "Wrong initial player")
    gate = read(versions[0]["folder"] / "index.json")["worlds"]["gate"]
    start = command(log, "save", [exe, "--headless", "--json", "--world", "gate", "--save", progress,
                                  "--ticks", "300"], home, code=1)
    check(start["saved"] and start["tick"] == 300 and start["world_revision"] == gate["world_revision"], "Save")
    saved = digest(progress)
    snapshot("initial", old, False, "clean", "confirmed")
    required = None
    for name in ("zero", "minus_one"):
        limit = 0 if name == "zero" else required - 1
        details = invoke(name, "update", dict(desired, max_bytes=limit), error="RESOURCE_EXHAUSTED")
        if name == "zero":
            required = details["required_bytes"]
        check(required > limit and details == dict(required_bytes=required, available_bytes=limit), name)
        snapshot(name, old, False, "clean", "confirmed")
        log["events"][-1].update(error="RESOURCE_EXHAUSTED", **details)
    desired["max_bytes"] = required
    invoke("bad_probe", "update", rejected_probe(home, old), error="EXECUTION_FAILED")
    snapshot("synthetic_probe", old, False, "previous_preserved", "verified")
    log["events"][-1].update(error="EXECUTION_FAILED")
    for op, request, src, dst in (
        ("update", desired, old, new),
        ("rollback", dict(expected_release_id=new, release_id=old), new, old),
    ):
        for point in (["copying"] if op == "update" else []) + ["before_switch", "after_switch"]:
            label = op + "-" + point
            invoke(label, op, request, crash=point, key=op)
            committed = point == "after_switch"
            disk = snapshot(label, dst if committed else src, committed or op == "rollback",
                            "committed" if committed else "previous_preserved",
                            "copying" if point == "copying" else "probed", complete=committed)
            check((op in disk["requests"]) == committed, "Receipt at wrong point")
            event = log["events"][-1]
            tx = event["journal"]["transaction"]
            check(event["journal"]["operation"] == "game.install." + op, "Wrong transaction operation")
            if committed:
                check(disk["requests"][op]["transaction"] == tx, "Receipt points to another transaction")
            if op == "update":
                # Also check the unselected directory left by the two pre-commit interruptions.
                copy = state.parent / ("version-" + tx)
                expected = Path(desired["source"])
                names = ["manifest.json"] if point == "copying" else sorted(
                    p.relative_to(expected).as_posix() for p in expected.rglob("*") if p.is_file())
                check(sorted(p.relative_to(copy).as_posix() for p in copy.rglob("*") if p.is_file()) == names
                      and all(digest(copy / n) == digest(expected / n) for n in names), "Unexpected staged files")
                event["candidate_files_checked"] = len(names)
        retry = invoke(op + "-retry", op, request, key=op)
        check(retry["replayed"] and retry["current"] == dst, "No replay")
    for tick in (303, 5207):
        check(len({e["digest"] for e in log["events"] if e["tick"] == tick}) == 1, "Progress diverged")
    return log


def delta(home, versions, fault_pin):
    before, after = BASE / "estuary/packages", BASE / "inlet/packages"
    folder = before.parent / "離線 測試" / PLATFORM / "player"
    installer = folder / INSTALL
    pin = installed_files(folder, package(before, ESTUARY, "player")["row"])[INSTALL]
    updater, bundle = unpack(KIT, home)
    results = dict(products={}, bundle=bundle, installer=pin)
    with repository(home, before, after, platform=PLATFORM) as repo:
        for product in ROLES:
            work = home / product
            work.mkdir()
            old = package(before, ESTUARY, product)
            new = package(after, versions[1]["index"], product)
            log = exercise(work, old, new, updater, installer, pin, repo)
            item = inspect(log, work, work / "單獨 安裝", installer, old, "coexisting")
            check(set(item["versions"]) == {old["release"], new["release"]}, "Missing version")
            for v, expected in zip((old, new), versions):
                world_inventory(Path(item["versions"][v["release"]]["path"]), v, expected)
            results["products"][product] = dict(
                commands=len(log["commands"]), prior=log["prior"], current=log["current"],
                rejected=log["rejected"], baseline=log["baseline"], updated=log["updated"], restored=log["restored"])
            print(PLATFORM, product, log["current"]["transferred"], "delta and rollback OK", flush=True)
            if product == "player":
                native = home / "native"
                native.mkdir()
                results["faults"] = faults(native, work / "cache", (old, new), installer, fault_pin)
                print(PLATFORM, "native recovery OK", flush=True)
    return results


def summarize(directory, batch, identity):
    results = {}
    for platform in ("windows-x64", "linux-x64"):
        pair = results[platform] = {}
        for case in ("https", "delta"):
            data = read(directory / f"{batch}-{platform}-{case}.json")
            check(data["identity"] == identity and data["platform"] == platform and data["case"] == case,
                  "Different run, platform or source")
            pair[case] = data["result"]
        full, patch = pair["https"], pair["delta"]
        check(full["bundle"] == patch["bundle"] and full["installer"] == patch["installer"] and
              full["cases"]["signature"]["target_requests"] == 0 and full["cases"]["interrupted"]["sent"] == 65536,
              "Different updater, signature or interruption evidence")
        check(set(patch["products"]) == set(ROLES), "Missing products")
        for product, item in patch["products"].items():
            t = item["current"]
            check(item["baseline"] == item["restored"] and t["byte_equal"] and t["mode"] == "delta"
                  and t["transferred"] < t["full_bytes"] and item["rejected"]["target_requests"] == 0, product)
        events = patch["faults"]["events"]
        check([e["case"] for e in events] ==
              ["initial", "zero", "minus_one", "synthetic_probe", "update-copying", "update-before_switch",
               "update-after_switch", "rollback-before_switch", "rollback-after_switch"] and
              len({e["save_sha256"] for e in events}) == 1, "Missing transaction or changed save")
    check(len({r["delta"]["faults"]["events"][-1]["digest"] for r in results.values()}) == 1,
          "Different gate outcome")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=["https", "delta", "summary"])
    parser.add_argument("--after-pin", required=True, help="可信 Inlet 索引 SHA-256")
    parser.add_argument("--fault-pin", help="僅 delta 需要，當前平台的獨立中斷工具 SHA-256")
    parser.add_argument("--batch", required=True, help="兩端共用新批次名稱")
    args = parser.parse_args()
    if not re.fullmatch("[a-zA-Z0-9_-]{1,48}", args.batch) or (args.case == "delta") != bool(args.fault_pin):
        parser.error("Check batch name and fault pin")
    directory = BASE / "inlet-delta"
    directory.mkdir(exist_ok=True)
    platform = "both" if args.case == "summary" else PLATFORM
    out = directory / f"{args.batch}-{platform}-{args.case}.json"
    check(not out.exists() and digest(KIT / "manifest.json") == KIT_PIN, "Existing result or unexpected kit")
    versions = [identity("estuary", ESTUARY), identity("inlet", args.after_pin)]
    check(versions[0]["id"] != versions[1]["id"] and
          all(versions[0]["worlds"][k] == versions[1]["worlds"][k] for k in ("gate", "lamp")),
          "Expected unchanged authored worlds in two different releases")
    inputs = dict(versions=versions, portable_manifest=KIT_PIN, script_sha256=digest(Path(__file__)))
    if args.case == "summary":
        result = summarize(directory, args.batch, inputs)
    else:
        with TemporaryDirectory(prefix="b3d-inlet-") as tmp:
            home = Path(tmp).resolve()
            result = (full_download(home, args.after_pin) if args.case == "https" else
                      delta(home, versions, args.fault_pin))
    with out.open("x", encoding="utf8", newline="\n") as stream:
        json.dump(dict(case=args.case, platform=platform, identity=inputs, result=result),
                  stream, sort_keys=True, indent=2, ensure_ascii=False)
        stream.write("\n")
    print(out.name, "OK")


if __name__ == "__main__":
    main()
