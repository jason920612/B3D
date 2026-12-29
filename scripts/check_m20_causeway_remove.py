"""M20-A08. Verify removal, separate saves and shared chunks in three disposable installations."""
import argparse
import json
from pathlib import Path
import platform
import re
from tempfile import TemporaryDirectory

from check_m20_causeway_delta import (HEADLAND, KIT_PIN, PLATFORM, PROJECT, SUFFIX, check, command, digest,
                                      installed_files, player, read, repository, run, unpack, world_inventory)

CAUSEWAY = "551a545ae567ecd5b21db672d2e95d3fa7d2b63ab61e8215816ae3d4b93bb727"
SOURCES = {"graphics": "e45935761d59e85402832d5f252f8f47995887fa6fdf83f8734e7f8e4972f812",
           "headland": HEADLAND}
DOCS = PROJECT / "docs/game"


def exercise(home, previous, current, old, new, installer, pin, updater):
    cache = home / "cache"
    roots = {key: home / key for key in "ABC"}
    saves = home / "saves"
    saves.mkdir(mode=0o700)
    original, copied, advanced = saves/"source.json", saves/"converted.json", saves/"advanced.json"
    earlier, later = old["release"], new["release"]
    versions = {earlier: old, later: new}
    log = dict(previous=earlier, current=later, commands=[], references={}, transfers={}, progress={})
    player_name = "b3d-player" + SUFFIX

    def state(key):
        return digest(roots[key] / ".b3d-install/state.json")

    def native(label, op, keys, *, denied=False, **params):
        request = dict(protocol="1.0", request_id=label, targets=[str(roots[k]) for k in keys],
                       operation="game.install." + op, parameters=params, options=dict(idempotency_key=label))
        reply = command(log, label, [installer, "--json"], home, request, code=5 if denied else 0)
        if denied:
            check(reply["error"]["code"] == "REVISION_CONFLICT", "active removal")
            return reply["error"]["code"]
        items = reply["result"]["items"]
        check(reply["success"] and len(items) == len(keys) and
              all(Path(r["target"]) == roots[k] for r, k in zip(items, keys)), label)
        return dict(zip(keys, items))

    def inventory(label, memberships):
        items = native(label, "inspect", list(memberships))
        refs = {}
        for key, item in items.items():
            active, *others = memberships[key]
            check(item["current"] == active and set(item["versions"]) == {active, *others} and
                  item["recovery"] == "clean" and not item["retained"], label)
            for rid, detail in item["versions"].items():
                version = versions[rid]
                folder = Path(detail["path"]).resolve(strict=True)
                check(folder.is_relative_to(roots[key]) and detail["verified"] and
                      detail["trusted_index_sha256"] == version["index"] and
                      detail["manifest_digest"] == version["row"]["manifest_digest"], "verified installation")
                installed_files(folder, version["row"])
                if rid == later:
                    world_inventory(folder, version, dict(id=rid, worlds=read(current/"index.json")["worlds"],
                                                          entry="coast"))
                for part in version["row"]["chunks"]:
                    chunk = cache / "chunks" / part["sha256"]
                    check(chunk.stat().st_size == part["size"] and digest(chunk) == part["sha256"], "cache digest")
                    refs.setdefault(part["sha256"], []).append(dict(root=key, release=rid,
                                                                    offset=part["offset"], size=part["size"]))
        check(set(refs) == {p.name for p in (cache/"chunks").iterdir()}, "unexpected chunks")
        log["references"][label] = refs
        return items

    def install(repo, label, key, version, expected):
        source = "prior" if version is old else "current"
        first = len(repo["requests"])
        cmd = [updater, "update", "--repository", repo[source], "--root", repo["root"],
               "--root-sha256", digest(repo["root"]), "--cache", cache, "--target", roots[key],
               "--installer", installer, "--installer-sha256", pin, "--product", "player",
               "--expected-release-id", expected, "--release-id", version["release"], "--idempotency-key", label]
        body = command(log, label, cmd, home)["result"]
        row, transfer = version["row"], body["transfer"]
        requests = repo["requests"][first:]
        actual = [r for r in requests if r["path"].endswith(row["filename"])]
        check(body["items"][0]["current"] == version["release"] and body["index_sha256"] == version["index"]
              and body["installer_sha256"] == pin and digest(cache/"archives"/row["artifact_id"]) == row["artifact_id"]
              and transfer["downloaded_bytes"] == sum(r["size"] for r in actual), label)
        if key == "C":
            check(transfer["mode"] == "cache" and transfer["reused_bytes"] == row["size"] and
                  transfer["reused_chunks"] == len(row["chunks"]) and not actual and not transfer["requests"]
                  and any(r["path"] == "/metadata/timestamp.json" for r in requests), "shared chunk rebuild")
        log["transfers"][label] = {k: transfer[k] for k in ("mode", "downloaded_bytes", "reused_bytes",
                                                           "reused_chunks", "requests", "artifact_id")}

    def partial(label, exe, path, ticks, load=None, world=None):
        cmd = [exe, "--headless", "--ticks", str(ticks), "--save", path]
        if load:
            cmd.extend(["--load", load])
        if world:
            cmd.extend(["--world", world])
        reply = command(log, label, cmd, home, code=1)
        check(reply["saved"] and reply["policy"]["reason"] == "tick_budget" and
              (not load or reply["loaded"]), label)
        record = read(path)
        if record["format"] == "island.save.1":
            tick = record["session"]["tick"]
        else:
            tick = record["sections"]["world"]["tick"]
        check(reply["tick"] == tick, "saved progress")
        log["progress"][label] = dict(tick=tick, format=record["format"], sha256=digest(path))

    def finish(label, exe, path):
        reply = command(log, label, [exe, "--headless", "--load", path], home)
        check(reply["loaded"] and reply["policy"]["status"] == "completed" and reply["observation"]["returned"], label)
        log.setdefault("completed", {})[label] = dict(tick=reply["tick"], digest=reply["digest"])
        return reply["digest"]

    with repository(home, previous, current, platform=PLATFORM, product="player") as repo:
        install(repo, "initial_A", "A", old, "none")
        a = inventory("initial", {"A": [earlier]})["A"]
        old_exe = Path(a["path"]) / player_name
        partial("original", old_exe, original, 1400)
        original_sha = digest(original)
        install(repo, "upgrade_A", "A", new, earlier)
        install(repo, "shared_B", "B", new, "none")
        before = inventory("before", {"A": [later, earlier], "B": [later]})
        removable = Path(before["A"]["path"])
        newer = removable / player_name
        retained = Path(before["B"]["path"]) / player_name
        check(removable != retained.parent, "independent installations")
        peer = state("B")
        source = original
        if log["progress"]["original"]["format"] == "island.save.1":
            conversion = command(log, "convert", [newer, "--migrate-save", original, copied], home)
            check(conversion["from"] == "island.save.1" and conversion["to"] == "island.save.2" and
                  conversion["source_preserved"] and conversion["tick"] == 1400, conversion)
            log["migration"] = dict(conversion, copy_sha256=digest(copied))
            source = copied
        partial("advanced", newer, advanced, 400, load=source)
        check(log["progress"]["advanced"]["tick"] == 1800 and digest(original) == original_sha and
              digest(advanced) != original_sha, "two distinct saves")
        lamp = saves / "lamp.json"
        partial("lamp", newer, lamp, 12, world="lamp")
        hashes = {s: digest(s) for s in (original, advanced, lamp, source)}
        active = state("A")
        log["active_attempt"] = native("deny_active", "remove", "A", denied=True,
                                       expected_release_id=later, release_id=later)
        check(active == state("A") and newer.exists(), "active version untouched")
        native("rollback", "rollback", "A", expected_release_id=later, release_id=earlier)
        inventory("rollback_done", {"A": [earlier, later], "B": [later]})
        check(log["references"]["rollback_done"] == log["references"]["before"], "rollback lost references")
        old_result = finish("rollback_read", old_exe, original)
        if source == copied:
            detail = {"commands": []}
            rc, reply = run(detail, "old_format_guard", [old_exe, "--headless", "--load", advanced], cwd=home)
            check(rc != 0 and reply["error"]["code"] == "REVISION_CONFLICT", "downconversion")
            log["old_reads_new"] = reply["error"]["code"]
            log["commands"].append(dict(label="old_format_guard", exit_code=rc))
        else:
            log["old_reads_new"] = finish("old_format_read", old_exe, advanced)
        check(all(digest(p) == h for p, h in hashes.items()), "old reader modified saves")
        result = native("remove", "remove", "A", expected_release_id=earlier, release_id=later)["A"]
        check(result["cleanup"]["status"] == "removed" and not removable.exists(), "physical removal")
        log["cleanup"] = result["cleanup"]
        after = inventory("after", {"A": [earlier], "B": [later]})
        check(Path(after["B"]["path"]) == retained.parent and state("B") == peer, "peer state")
        for key, refs in log["references"]["before"].items():
            kept = [r for r in refs if r["root"] != "A" or r["release"] != later]
            check(kept and kept == log["references"]["after"][key], "reference retention")
        # Exclude whole-file reuse only in this test's private cache.
        for kind in ("archives", "staged"):
            (cache/kind/new["row"]["artifact_id"]).rename(home / ("held-" + kind))
        install(repo, "rebuild_C", "C", new, "none")
        final = inventory("rebuilt", {"A": [earlier], "B": [later], "C": [later]})
    check(old_result == finish("offline_A", old_exe, original), "old outcome")
    rebuilt = Path(final["C"]["path"]) / player_name
    check(finish("offline_B", retained, advanced) == finish("offline_C", rebuilt, advanced), "new outcome")
    resumed = command(log, "offline_lamp", [rebuilt, "--headless", "--load", lamp, "--ticks", "3"], home, code=1)
    check(resumed["content_world_id"] == "lamp" and resumed["loaded"] and resumed["tick"] == 15, "world save")
    check(all(digest(p) == h for p, h in hashes.items()) and state("B") == peer, "peer or save changed")
    log.update(saves_preserved=True, offline_lamp_tick=resumed["tick"], unchanged_peer_state_sha256=peer,
               removed_release=later, retained_release=earlier, directory_absent=not removable.exists())
    return log


def summarize(base, folder, batch):
    summary = dict(scope="Local HTTP loopback, temporary TUF keys, private roots with offline recovery",
                   script_sha256=digest(Path(__file__)), indexes=dict(SOURCES, causeway=CAUSEWAY), platforms={})
    for system in ("windows-x64", "linux-x64"):
        path = folder / f"{batch}-{system}.json"
        report = read(path)
        check(report["passed"] and report["platform"] == system and report["indexes"] == summary["indexes"]
              and report["script_sha256"] == summary["script_sha256"] and set(report["cases"]) == set(SOURCES),
              "Report identity")
        host = dict(host=report["host"], updater_sha256=report["updater"]["sha256"],
                    installer_sha256=report["installer_sha256"], report_sha256=digest(path), cases={})
        for key, row in report["cases"].items():
            refs = row["references"]
            check(row["cleanup"]["status"] == "removed" and row["directory_absent"] and row["saves_preserved"]
                  and row["active_attempt"] == "REVISION_CONFLICT" and row["offline_lamp_tick"] == 15
                  and refs["before"] == refs["rollback_done"], "Removal")
            progress = row["progress"]
            check(progress["original"]["tick"] == 1400 and progress["advanced"]["tick"] == 1800 and
                  progress["original"]["sha256"] != progress["advanced"]["sha256"], "Progress")
            if key == "graphics":
                check(row["migration"]["tick"] == 1400 and row["old_reads_new"] == "REVISION_CONFLICT",
                      "Migration guard")
            check(row["completed"]["offline_A"] == row["completed"]["rollback_read"] and
                  row["completed"]["offline_B"] == row["completed"]["offline_C"], "Offline outcomes")
            for origin, release, owners in ((key, row["previous"], ["A"]), ("causeway", row["current"], ["B","C"])):
                index = base / origin / "packages/index.json"
                check(digest(index) == summary["indexes"][origin] and read(index)["release_id"] == release, "Index")
                product, = [x for x in read(index)["packages"] if x["product"] == "player" and x["platform"] == system]
                for chunk in product["chunks"]:
                    expected = ["A", "B"] if origin == "causeway" else ["A"]
                    for point, roots in (("before", expected), ("after", owners[:1]), ("rebuilt", owners)):
                        check([v["root"] for v in refs[point][chunk["sha256"]] if v["release"] == release] == roots,
                              "References")
            rebuild = row["transfers"]["rebuild_C"]
            check(rebuild["mode"] == "cache" and rebuild["downloaded_bytes"] == rebuild["requests"] == 0
                  and rebuild["reused_bytes"] == product["size"] and rebuild["artifact_id"] == product["artifact_id"],
                  "Rebuilt from preserved chunks")
            host["cases"][key] = {k: v for k, v in row.items() if k not in ("commands", "references", "transfers")}
            host["cases"][key].update(commands=len(row["commands"]), rebuild=rebuild,
                                      references={k: refs[k] for k in ("before", "after", "rebuilt")})
        summary["platforms"][system] = host
    return summary


def measure(base):
    target = base / "causeway/packages"
    new = player(target, CAUSEWAY)
    folder = target.parent / "離線 測試" / PLATFORM / "player"
    installer = folder / ("b3d-install" + SUFFIX)
    pin = installed_files(folder, new["row"])[installer.name]
    kit = base / "delta-portable-5190ee4c/archives"
    check(digest(kit/"manifest.json") == KIT_PIN, "portable updater pin")
    result = dict(platform=PLATFORM, host=platform.platform(), installer_sha256=pin, cases={},
                  script_sha256=digest(Path(__file__)), indexes=dict(SOURCES, causeway=CAUSEWAY))
    with TemporaryDirectory(prefix="b3d-remove-") as tmp:
        home = Path(tmp).resolve()
        exe, result["updater"] = unpack(kit, home)
        for key, source_pin in SOURCES.items():
            area = home / key
            area.mkdir()
            prior = base / key / "packages"
            old = player(prior, source_pin)
            result["cases"][key] = exercise(area, prior, target, old, new, installer, pin, exe)
            print(PLATFORM, key, "OK", flush=True)
    result["passed"] = True
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--m20-root", type=Path, default=PROJECT / ".runtime/m20")
    parser.add_argument("--batch", required=True)
    parser.add_argument("--summarize", action="store_true")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--summary", type=Path, default=DOCS/"M20_CAUSEWAY_REMOVE.json")
    args = parser.parse_args()
    check(re.fullmatch("[a-zA-Z0-9_-]{1,48}", args.batch), "batch")
    base = args.m20_root.resolve()
    out = base / "causeway-remove"
    out.mkdir(exist_ok=True)
    if args.summarize:
        result = summarize(base, out, args.batch)
        if args.write:
            args.summary.write_text(json.dumps(result, indent=2)+"\n", encoding="utf8", newline="\n")
        check(result == read(args.summary), "Summary mismatch")
        print("Verified", args.summary)
        raise SystemExit
    path = out / f"{args.batch}-{PLATFORM}.json"
    check(not path.exists(), "Use a new batch name")
    outcome = measure(base)
    with path.open("x", encoding="utf8", newline="\n") as stream:
        json.dump(outcome, stream, indent=2)
