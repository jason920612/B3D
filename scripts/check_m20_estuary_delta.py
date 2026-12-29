"""Run an isolated installed Causeway → Estuary upgrade with original saves and input tracks."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

from check_m20_causeway_delta import (
    PLATFORM, SUFFIX, KIT_PIN, PROJECT, ROLES, _json, check, command, digest, exercise,
    inspect, installed_files, package, player, read, repository, run, unpack, verify, world_inventory,
)


CAUSEWAY = "551a545ae567ecd5b21db672d2e95d3fa7d2b63ab61e8215816ae3d4b93bb727"
AUTHORED = ("gate", "lamp")


def releases(args):
    result = []
    for folder, pin, expected in ((args.before, CAUSEWAY, {"coast", *AUTHORED}),
                                  (args.after, args.after_pin, {"coast", *AUTHORED})):
        path = folder / "index.json"
        check(digest(path) == pin, "Untrusted local index")
        index = read(path)
        release = index.pop("release_id")
        check(sha256(_json(index).rstrip(b"\n")).hexdigest() == release and
              set(index["targets"]) == set(index["worlds"]) == expected and
              index["entry_world_id"] == "coast" and index["worlds"]["coast"]["source"] == "embedded",
              "Unexpected release identity or worlds")
        result.append(dict(id=release, worlds=index["worlds"], entry=index["entry_world_id"], index=pin))
    before, after = [v["worlds"] for v in result]
    for name in AUTHORED:
        check(all(before[name][k] != after[name][k] for k in ("content_sha256", "world_revision")),
              "Expected two different authored revisions")
    return result


def wrong_binding(log, work, exe, name, slot, trace, after):
    """Keep the old content and point only the identity at the actual replacement revision."""
    original = read(slot)
    old = original["sections"]["simulation"]["package_world"]["world_revision"]
    changed = after["world_revision"]
    prefix = name + "-mismatch"
    output = work / prefix

    def reject(kind, argv, code, message=None):
        error = command(log, prefix + "-" + kind, [exe, "--headless", "--json", *argv], work, code=2)["error"]
        check(error["code"] == code and (not message or error["message"] == message), error)
        return dict(code=code, message=error["message"])

    # Preserve the native JSON number formatting. A stale envelope checksum would mask
    # the simulation's independent comparison against the embedded world revision.
    raw = slot.read_bytes()
    start = raw.index(b'"package_world":')
    data = raw[:start] + raw[start:].replace(old.encode(), changed.encode(), 1)
    parts = data.split(b'"sections":', 1)[1].rsplit(b',"sha256":', 1)[0]
    expected = original["sections"]
    expected["simulation"]["package_world"]["world_revision"] = changed
    check(json.loads(parts) == expected, "Only the package revision may change")
    output.write_bytes(data.replace(original["sha256"].encode(), sha256(parts).hexdigest().encode()))
    save = reject("save", ["--load", output], "INTEGRITY_ERROR", "Saved content and world differ")
    header, tail = trace.read_bytes().split(b"\n", 1)
    initial = json.loads(header)
    initial["initial"]["package_world"]["world_revision"] = changed
    output.write_bytes(json.dumps(initial).encode() + b"\n" + tail)
    replay = reject("replay", ["--replay", output], "REPLAY_DIVERGED")
    folder = work / (name + "-copy")
    shutil.copytree(exe.parent, folder)
    manifest = folder / "manifest.json"
    spec = read(manifest)
    check(dict(spec["worlds"][name], world_id=name) == after, "Unexpected new manifest")
    spec["worlds"][name]["world_revision"] = old
    manifest.write_bytes(_json(spec))
    error = command(log, prefix + "-package", [folder / exe.name, "--headless", "--json", "--world", name],
                    work, code=2)["error"]
    check(error["code"] == "INTEGRITY_ERROR" and error["message"] == "World identity or revision mismatch", error)
    return dict(save=save, replay=replay, package=dict(code=error["code"], message=error["message"]),
                force_load=reject("force-load", ["--world", name, "--load", slot], "INVALID_ARGUMENT"),
                force_replay=reject("force-replay", ["--world", name, "--replay", trace], "INVALID_ARGUMENT"))


def probe_destination(log, work, exe, source, after):
    """Characterize an explicit write to a duplicate slot, separately from loading and migration."""
    name = after["world_id"]
    slot = work / (name + "-duplicate")
    shutil.copyfile(source, slot)
    label = name + "-explicit-write"
    detail = {"commands": []}
    code, r = run(detail, label, [exe, "--headless", "--json", "--world", name, "--save", slot, "--ticks", "3"],
                  cwd=work)
    log["commands"].append(dict(label=label, exit_code=code, elapsed_ms=detail["commands"][0]["elapsed_ms"]))
    if code == 2:
        check(r["error"]["code"] == "REVISION_CONFLICT" and digest(slot) == digest(source), label)
        return "REVISION_CONFLICT"
    check(code == 1 and r["policy"]["reason"] == "tick_budget" and r["saved"] and
          read(slot)["sections"]["simulation"]["package_world"] == after and digest(slot) != digest(source), label)
    return "replaced"


def player_update(work, old, new, updater, installer, pin, repo, versions):
    target, cache = work / "installed", work / "cache"
    log = dict(product="player", before=old["release"], after=new["release"], commands=[])
    state = target / ".b3d-install/state.json"

    def update(label, desired):
        before = label == "prior"
        argv = [updater, "update", "--repository", repo[label], "--root", repo["root"],
                "--root-sha256", digest(repo["root"]), "--cache", cache, "--target", target,
                "--installer", installer, "--installer-sha256", pin, "--product", "player",
                "--idempotency-key", label, "--release-id", desired["release"],
                "--expected-release-id", "none" if before else old["release"]]
        if not before:
            argv.extend(["--delta-base-sha256", old["row"]["artifact_id"]])
        first = len(repo["requests"])
        response = command(log, label, argv, work, code=4 if label == "invalid" else 0)
        requests = repo["requests"][first:]
        check(requests and all(r["repo"] == label for r in requests), "Repository route")
        if label == "invalid":
            check(response["error"]["code"] == "PERMISSION_DENIED" and
                  all(r["path"].startswith("/metadata/") for r in requests), "Trust rejection")
            log["rejected"] = dict(code="PERMISSION_DENIED", target_requests=0)
            return
        result = response["result"]
        row = desired["row"]
        check(result["release_id"] == desired["release"] and result["index_sha256"] == desired["index"] and
              result["trust"]["target_sha256"] == row["artifact_id"] and result["trust"]["target_length"] == row["size"]
              and result["installer_sha256"] == pin, "New target authorization")
        artifact = cache / "archives" / row["artifact_id"]
        check(artifact.read_bytes() == (desired["folder"] / row["filename"]).read_bytes(), "Byte equality")
        verify(artifact, row)
        files = [r for r in requests if r["path"].startswith("/targets/") and not r["path"].endswith(".index.json")]
        transfer = result["transfer"]
        check(transfer["downloaded_bytes"] == sum(f["size"] for f in files) and
              transfer["request_log"] == [dict(status=r["status"], range=r["range"]) for r in files], "Wire data")
        if not before:
            check(len(files) == 1 and ".b3d-delta-" in files[0]["path"] and
                  transfer["mode"] == "delta" and transfer["delta"]["details"] == "verified" and
                  transfer["downloaded_bytes"] < row["size"], "Expected a smaller delta")
        log[label] = dict(mode=transfer["mode"], expected_sha256=row["artifact_id"], byte_equal=True,
                          requests=files, transferred=transfer["downloaded_bytes"], full_bytes=row["size"])

    def selected(label, version):
        item = inspect(log, work, target, installer, version, label)
        path = Path(item["path"])
        installed_files(path, version["row"])
        world_inventory(path, version, versions[0 if version == old else 1])
        exe = path / ("b3d-player" + SUFFIX)
        log[label] = dict(release_id=item["current"], executable_sha256=digest(exe), recovery=item["recovery"])
        return exe

    def switch(label, previous, destination):
        query = dict(protocol="1.0", request_id=label, operation="game.install.rollback",
                     targets=[str(target)], options=dict(idempotency_key=label),
                     parameters=dict(expected_release_id=previous["release"], release_id=destination["release"]))
        command(log, label, [installer, "--json"], work, query)

    def play(label, exe, spec, *options, ticks=None):
        argv = [exe, "--headless", "--json", *options]
        if ticks:
            argv += ["--ticks", str(ticks)]
        r = command(log, label, argv, work, code=1 if ticks else 0)
        check((r["content_world_id"], r["world_revision"], r["content_sha256"]) ==
              (spec["world_id"], spec["world_revision"], spec["content_sha256"]), label)
        if ticks:
            check(r["policy"]["reason"] == "tick_budget", label)
        else:
            check(r["tick"] == 5207 and r["observation"]["returned"], label)
        return r

    def slot(name, kind):
        return work / (name + "-" + kind + ".json")

    def assert_slot(file, spec):
        check(read(file)["sections"]["simulation"]["package_world"] == spec, "Saved world changed")
        return digest(file)

    def record(exe, spec, kind):
        name = spec["world_id"]
        path = slot(name, kind)
        r = play(name + "-" + kind, exe, spec, "--world", name, "--save", path, ticks=1400)
        check(r["saved"] and r["tick"] == 1400, kind)
        return dict(sha256=assert_slot(path, spec), tick=r["tick"], digest=r["digest"])

    update("prior", old)
    original = selected("baseline", old)
    progress = log["progress"] = {}
    for name in AUTHORED:
        before, after = [dict(v["worlds"][name], world_id=name) for v in versions]
        trace = slot(name, "trace")
        saved = record(original, before, "old")
        end = play(name + "-trace", original, before, "--world", name, "--trace", trace)
        with trace.open("rb") as stream:
            check(json.loads(stream.readline())["initial"]["package_world"] == before, "Trace identity")
        progress[name] = dict(before=before, after=after, original=saved, trace_sha256=digest(trace),
                              tick=end["tick"], digest=end["digest"])

    previous = digest(state)
    update("invalid", new)
    check(digest(state) == previous and not (cache / "archives" / new["row"]["artifact_id"]).exists(),
          "Untrusted switch")
    update("current", new)
    upgraded = selected("updated", new)
    for name, entry in progress.items():
        before, after = entry["before"], entry["after"]
        source, trace, continued = [slot(name, k) for k in ("old", "trace", "continued")]
        check(digest(source) == entry["original"]["sha256"] and digest(trace) == entry["trace_sha256"],
              "Upgrade changed the original records")
        done = play(name + "-continue", upgraded, before, "--load", source, "--save", continued)
        replay = play(name + "-replay", upgraded, before, "--replay", trace)
        check(replay["replayed"] and done["loaded"] and done["saved"] and
              done["digest"] == replay["digest"] == entry["digest"], "Old run diverged")
        entry.update(continued_sha256=assert_slot(continued, before), continued_digest=done["digest"],
                     replay_digest=replay["digest"], fresh=record(upgraded, after, "new"),
                     duplicate_destination=probe_destination(log, work, upgraded, source, after),
                     rejected=wrong_binding(log, work, upgraded, name, source, trace, after))

    switch("rollback", new, old)
    check(selected("restored", old) == original, "Original path")
    for name, entry in progress.items():
        done = play(name + "-restored", original, entry["before"], "--load", slot(name, "old"))
        check(done["loaded"] and done["digest"] == entry["digest"], "Rollback diverged")
        entry.update(rollback_digest=done["digest"])
        # A self-contained new save must also keep its own version on the old binary.
        resumed = play(name + "-new-on-old", original, entry["after"], "--load", slot(name, "new"), ticks=3)
        check(resumed["loaded"] and resumed["tick"] == 1403, "New progress on old installation")
        entry.update(reverse_tick=resumed["tick"], reverse_digest=resumed["digest"])
        for kind, expected in (("old", entry["original"]["sha256"]), ("new", entry["fresh"]["sha256"]),
                               ("continued", entry["continued_sha256"]), ("trace", entry["trace_sha256"])):
            check(digest(slot(name, kind)) == expected, "Changed progress after rollback")
        entry["preserved"] = True
    return log, target


def portable(args, versions):
    kit = args.m20_root / "delta-portable-5190ee4c/archives"
    check(digest(kit / "manifest.json") == KIT_PIN, "Portable manifest")
    old_player = player(args.before, CAUSEWAY)
    folder = args.before.parent / "離線 測試" / PLATFORM / "player"
    installer = folder / ("b3d-install" + SUFFIX)
    pin = installed_files(folder, old_player["row"])[installer.name]
    with TemporaryDirectory(prefix="b3d-est-") as tmp:
        home = Path(tmp).resolve()
        exe, meta = unpack(kit, home)
        result = dict(platform=PLATFORM, bundle=meta, installer_sha256=pin, products={})
        with repository(home, args.before, args.after, platform=PLATFORM, product=args.product) as repo:
            for product in ([args.product] if args.product else ROLES):
                work = home / product
                work.mkdir()
                old = package(args.before, CAUSEWAY, product)
                new = package(args.after, args.after_pin, product)
                if product == "player":
                    log, target = player_update(work, old, new, exe, installer, pin, repo, versions)
                else:
                    log = exercise(work, old, new, exe, installer, pin, repo)
                    target = work / "單獨 安裝"
                item = inspect(log, work, target, installer, old, "coexisting")
                check(len(item["versions"]) == 2, "Expected both versions")
                log["inventories"] = {}
                for release, identity in zip((old, new), versions):
                    info = item["versions"][release["release"]]
                    log["inventories"][release["release"]] = world_inventory(Path(info["path"]), release, identity)
                check(log["restored"] == log["baseline"], "Restored identity")
                result["products"][product] = log
                print(PLATFORM, product, log["current"]["transferred"], "rollback OK", flush=True)
        return result


def summary(folder, batch, versions):
    result = dict(schema="m20.estuary.delta.1", identities=versions, portable_manifest=KIT_PIN,
                  script_sha256=digest(Path(__file__)), loopback_only=True, platforms={})
    for platform in ("windows-x64", "linux-x64"):
        path = folder / f"{batch}-{platform}.json"
        report = read(path)
        check(report["platform"] == platform and report["passed"] and report["identities"] == versions and
              report["script_sha256"] == result["script_sha256"] and set(report["products"]) == set(ROLES),
              "Mismatched run")
        row = result["platforms"][platform] = dict(report_sha256=digest(path), bundle=report["bundle"],
                                                  installer_sha256=report["installer_sha256"], products={})
        for product, test in report["products"].items():
            transfer = test["current"]
            check(test["restored"] == test["baseline"] and test["before"] == versions[0]["id"] and
                  test["after"] == versions[1]["id"] and transfer["byte_equal"] and
                  transfer["mode"] == "delta" and transfer["transferred"] < transfer["full_bytes"] and
                  test["rejected"] == dict(code="PERMISSION_DENIED", target_requests=0), "Transition")
            row["products"][product] = dict(commands=len(test["commands"]), current=transfer,
                                            prior_sha256=test["prior"]["expected_sha256"],
                                            rejected=test["rejected"], restored=test["restored"],
                                            updated=test["updated"])
        row["progress"] = report["products"]["player"]["progress"]
        for name in AUTHORED:
            e = row["progress"][name]
            check(e["preserved"] and e["continued_digest"] == e["replay_digest"] ==
                  e["rollback_digest"] == e["digest"] and e["tick"] == 5207 and e["reverse_tick"] == 1403
                  and e["before"] == dict(versions[0]["worlds"][name], world_id=name)
                  and e["after"] == dict(versions[1]["worlds"][name], world_id=name)
                  and {k: v["code"] for k, v in e["rejected"].items()} ==
                  dict(package="INTEGRITY_ERROR", save="INTEGRITY_ERROR", replay="REPLAY_DIVERGED",
                       force_load="INVALID_ARGUMENT", force_replay="INVALID_ARGUMENT"), name)
    win, linux = result["platforms"].values()
    for name in AUTHORED:
        check(win["progress"][name]["digest"] == linux["progress"][name]["digest"], "Platform divergence")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--m20-root", type=Path, default=PROJECT / ".runtime/m20")
    parser.add_argument("--after-pin", required=True, help="可信 Estuary 索引 SHA-256")
    parser.add_argument("--batch", required=True, help="新批次名，報告按平台命名")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--product", choices=ROLES, help="單項診斷，不納入完整報告")
    modes.add_argument("--summarize", action="store_true", help="合併兩平台完整結果")
    args = parser.parse_args()
    if not re.fullmatch("[a-zA-Z0-9_-]{1,48}", args.batch):
        parser.error("invalid batch")
    args.m20_root = args.m20_root.resolve()
    args.before, args.after = args.m20_root / "causeway/packages", args.m20_root / "estuary/packages"
    versions = releases(args)
    folder = args.m20_root / "estuary-delta"
    folder.mkdir(exist_ok=True)
    suffix = "-summary" if args.summarize else "-" + PLATFORM + ("-" + args.product if args.product else "")
    output = folder / f"{args.batch}{suffix}.json"
    check(not output.exists(), "Specify a fresh batch")
    if args.summarize:
        result = summary(folder, args.batch, versions)
    else:
        result = portable(args, versions)
        result.update(passed=True, script_sha256=digest(Path(__file__)), identities=versions)
    with output.open("x", encoding="utf8", newline="\n") as stream:
        json.dump(result, stream, indent=2, sort_keys=True, ensure_ascii=False)
        stream.write("\n")
    print(output.name, "OK")


if __name__ == "__main__":
    main()


