"""Check an installed Headland → Causeway transition without touching the preview channels."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent if HERE.name == "scripts" else HERE.parents[2]
sys.path.insert(0, str(PROJECT / "scripts"))
from check_m20_headland_delta import (PLATFORM, SUFFIX, KIT_PIN, check, digest, exercise, installed_files,
                                     package, player, repository, run, transport, unpack)
from b3d.m20_archive import _json, verify


HEADLAND = "8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975"
ROLES = ("player", "sdk", "server", "editor")


def read(path):
    return json.loads(path.read_bytes())


def releases(args):
    result = []
    for folder, pin, expected in ((args.before, HEADLAND, {"coast"}),
                                  (args.after, args.after_pin, {"coast", "lamp", "gate"})):
        path = folder / "index.json"
        check(digest(path) == pin, "Untrusted local index")
        index = read(path)
        release = index.pop("release_id")
        check(sha256(_json(index).rstrip(b"\n")).hexdigest() == release and
              set(index["targets"]) == set(index["worlds"]) == expected and
              index["entry_world_id"] == "coast" and index["worlds"]["coast"]["source"] == "embedded",
              "Unexpected release identity or worlds")
        result.append(dict(id=release, worlds=index["worlds"], entry=index["entry_world_id"], index=pin))
    return result


def world_inventory(folder, version, expected):
    path = folder / "manifest.json"
    check(digest(path) == version["row"]["manifest_digest"], "Installed manifest")
    meta = read(path)
    check(meta["worlds"] == expected["worlds"] and meta["entry_world_id"] == expected["entry"] and
          version["release"] == expected["id"], "Installed world revisions")
    assets = {}
    if meta["product"] in ("player", "editor"):
        for world, info in expected["worlds"].items():
            if world == "coast":
                continue
            key = "worlds/" + sha256(world.encode("utf8")).hexdigest() + ".json"
            target = folder / key
            check(digest(target) == info["content_sha256"] and
                  read(target)["_b3d_world"] == dict(world_id=world, world_revision=info["world_revision"]),
                  "M8 world binding")
            assets[key] = info["content_sha256"]
    files = {f["path"]: f["sha256"] for f in meta["files"] if f["path"].startswith("worlds/")}
    present = {p.relative_to(folder).as_posix() for p in (folder / "worlds").rglob("*") if p.is_file()}
    check(files == assets and set(assets) == set(meta["asset_sources"]) == present, "Unexpected world files")
    return dict(manifest_sha256=digest(path), worlds=sorted(meta["worlds"]), files=assets)


def command(log, label, argv, root, stdin=None, code=0):
    detail = {"commands": []}
    actual, result = run(detail, label, argv, cwd=root, stdin=stdin)
    log["commands"].append(dict(label=label, exit_code=actual, elapsed_ms=detail["commands"][0]["elapsed_ms"]))
    check(actual == code, (label, actual, result.get("error")))
    return result


def inspect(log, work, target, installer, expected, label):
    request = dict(protocol="1.0", request_id=label, operation="game.install.inspect",
                   targets=[str(target)], parameters={})
    item, = command(log, label, [installer, "--json"], work, request)["result"]["items"]
    check(item["current"] == expected["release"] and item["recovery"] == "clean", label)
    for current in item["versions"].values():
        check(current["verified"] and Path(current["path"]).resolve().is_relative_to(target), "Version path")
    check(item["versions"][expected["release"]]["trusted_index_sha256"] == expected["index"], "Index pin")
    return item


def player_update(work, old, new, updater, installer, pin, repo):
    target, cache = work / "installed", work / "cache"
    log = dict(product="player", before=old["release"], after=new["release"], commands=[])
    state = target / ".b3d-install/state.json"
    old_save = work / "old.json"
    advanced = work / "continued.json"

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
            check(len(files) == 1 and ".b3d-delta-" in files[0]["path"] and transfer["mode"] == "delta" and
                  transfer["downloaded_bytes"] < row["size"], "Expected a smaller delta")
        log[label] = dict(mode=transfer["mode"], expected_sha256=row["artifact_id"], byte_equal=True,
                          requests=files, transferred=transfer["downloaded_bytes"], full_bytes=row["size"])

    def selected(label, version):
        item = inspect(log, work, target, installer, version, label)
        path = Path(item["path"])
        installed_files(path, version["row"])
        exe = path / ("b3d-player" + SUFFIX)
        log[label] = dict(release_id=item["current"], executable_sha256=digest(exe), recovery=item["recovery"])
        return exe

    def switch(label, previous, destination):
        query = dict(protocol="1.0", request_id=label, operation="game.install.rollback",
                     targets=[str(target)], options=dict(idempotency_key=label),
                     parameters=dict(expected_release_id=previous["release"], release_id=destination["release"]))
        command(log, label, [installer, "--json"], work, query)

    def play(label, exe, *args, ticks=None):
        argv = [exe, "--headless", "--json", *args]
        if ticks:
            argv += ["--ticks", str(ticks)]
        result = command(log, label, argv, work, code=1 if ticks else 0)
        if ticks:
            check(result["policy"]["reason"] == "tick_budget", label)
        else:
            check(result["loaded"] and result["observation"]["returned"] and result["policy"]["done"], label)
        return result

    update("prior", old)
    original = selected("baseline", old)
    start = play("save_headland", original, "--save", old_save, ticks=1400)
    check(start["tick"] == 1400 and start["saved"], "Old save")
    before_state, initial = digest(state), digest(old_save)
    update("invalid", new)
    check(digest(state) == before_state and digest(old_save) == initial and
          not (cache / "archives" / new["row"]["artifact_id"]).exists(), "Rejected switch")
    update("current", new)
    upgraded = selected("updated", new)
    listing = command(log, "list", [upgraded, "--list-worlds", "--json"], work)
    check(listing["entry_world_id"] == "coast" and listing["gameplay_world_id"] == "island" and
          listing["worlds"] == read(new["folder"] / "index.json")["worlds"], "Installed world listing")
    log["listing"] = listing
    done = play("adopt", upgraded, "--load", old_save, "--save", advanced)
    check(digest(old_save) == initial and done["saved"], "Preserve source")
    saves = {}
    for name, spec in listing["worlds"].items():
        slot = work / (name+".json")
        first = play("save_"+name, upgraded, "--world", name, "--save", slot, ticks=12)
        check(first["saved"] and first["content_world_id"] == name and
              read(slot)["sections"]["simulation"]["package_world"] == dict(spec, world_id=name), "World save")
        saves[name] = digest(slot)
    adopted = digest(advanced)
    switch("rollback", new, old)
    check(selected("restored", old) == original, "Original path")
    replay = play("resume", original, "--load", old_save)
    check(done["digest"] == replay["digest"] and done["tick"] == replay["tick"] == 5207, "Mission divergence")
    switch("reactivate", old, new)
    check(selected("reactivated", new) == upgraded, "Reactivate installed copy")
    reopened = {}
    for name, saved in saves.items():
        slot = work / (name+".json")
        resumed = play("load_"+name, upgraded, "--load", slot, ticks=3)
        check(resumed["loaded"] and resumed["tick"] == 15 and resumed["content_world_id"] == name
              and resumed["world_revision"] == listing["worlds"][name]["world_revision"] and
              digest(slot) == saved, "Reopen world after rollback")
        reopened[name] = dict(saved_tick=12, resumed_tick=resumed["tick"], save_sha256=saved)
    switch("final_restore", new, old)
    check(digest(old_save) == initial and digest(advanced) == adopted and initial != adopted, "Save retention")
    log["progress"] = dict(initial=initial, continued=adopted, before_tick=start["tick"],
                           after_tick=done["tick"], rollback_tick=replay["tick"], gameplay_digest=done["digest"],
                           reopened=reopened)
    return log, target


def mismatch(args, work, updater, installer, pin, target, old, new):
    """Authorize a deliberately misbound test index in a disposable repository, never the release channel."""
    bad = work / "misbound"
    bad.mkdir()
    index = read(args.after / "index.json")
    index.pop("release_id")
    index["worlds"]["lamp"]["world_revision"] = "0" * 64
    index["release_id"] = sha256(_json(index).rstrip(b"\n")).hexdigest()
    check(index["release_id"] != new["release"], "Bad test index")
    (bad / "index.json").write_bytes(_json(index))
    for row in index["packages"]:
        name = row["filename"]
        check(re.fullmatch(r"b3d-[a-z]+-(?:windows-x64\.zip|linux-x64\.tar\.gz)", name), name)
        shutil.copyfile(args.after / name, bad / name)
    cache = work / "misbound-cache"
    state = target / ".b3d-install/state.json"
    before = digest(state)
    log = dict(commands=[])
    with repository(work, args.before, bad, platform=PLATFORM, product="sdk") as repo:
        cmd = [updater, "update", "--repository", repo["current"], "--root", repo["root"],
               "--root-sha256", digest(repo["root"]), "--cache", cache, "--target", target,
               "--installer", installer, "--installer-sha256", pin, "--product", "sdk",
               "--idempotency-key", "mismatch", "--release-id", index["release_id"],
               "--expected-release-id", old["release"]]
        response = command(log, "world_mismatch", cmd, work, code=7)
    artifact_id = new["row"]["artifact_id"]
    check(response["error"]["code"] == "EXECUTION_FAILED" and
          "worlds" in response["error"]["message"] and digest(cache / "archives" / artifact_id) == artifact_id and
          not (cache / "staged" / artifact_id).exists() and digest(state) == before, "World mismatch not isolated")
    return dict(temporary_release=index["release_id"], reason=response["error"]["message"],
                installed_state_unchanged=True, staged=False, code=response["error"]["code"])


def portable(args, versions):
    kit = args.m20_root / "delta-portable-5190ee4c/archives"
    check(digest(kit / "manifest.json") == KIT_PIN, "Portable manifest")
    old_player = player(args.before, HEADLAND)
    folder = args.before.parent / "離線 測試" / PLATFORM / "player"
    installer = folder / ("b3d-install" + SUFFIX)
    pin = installed_files(folder, old_player["row"])[installer.name]
    with TemporaryDirectory(prefix="b3d-cw-") as tmp:
        home = Path(tmp).resolve()
        exe, meta = unpack(kit, home)
        result = dict(platform=PLATFORM, bundle=meta, installer_sha256=pin, products={})
        with repository(home, args.before, args.after, platform=PLATFORM, product=args.product) as repo:
            for product in ([args.product] if args.product else ROLES):
                work = home / product
                work.mkdir()
                old = package(args.before, HEADLAND, product)
                new = package(args.after, args.after_pin, product)
                if product == "player":
                    log, target = player_update(work, old, new, exe, installer, pin, repo)
                else:
                    log = exercise(work, old, new, exe, installer, pin, repo)
                    target = work / "單獨 安裝"
                if product == "sdk":
                    log["misbound"] = mismatch(args, work, exe, installer, pin, target, old, new)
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("transport", "portable"))
    parser.add_argument("--after-pin", required=True, help="可信 Causeway 索引 SHA-256")
    parser.add_argument("--m20-root", type=Path, default=PROJECT / ".runtime/m20")
    parser.add_argument("--batch", required=True, help="新批次名，報告按平台及模式命名")
    parser.add_argument("--product", choices=ROLES, help="單項可攜測試，不納入完整矩陣")
    args = parser.parse_args()
    if not re.fullmatch("[a-zA-Z0-9_-]{1,48}", args.batch):
        parser.error("invalid batch")
    if args.product and args.mode != "portable":
        parser.error("--product requires portable")
    args.m20_root = args.m20_root.resolve()
    args.before, args.after = args.m20_root / "headland/packages", args.m20_root / "causeway/packages"
    args.before_pin = HEADLAND
    versions = releases(args)
    folder = args.m20_root / "causeway-delta"
    folder.mkdir(exist_ok=True)
    suffix = "-" + args.product if args.product else ""
    output = folder / f"{args.batch}-{PLATFORM.split('-')[0]}-{args.mode}{suffix}.json"
    check(not output.exists(), "Specify a new batch name")
    result = transport(args) if args.mode == "transport" else portable(args, versions)
    result.update(passed=True, before_pin=HEADLAND, after_pin=args.after_pin,
                  script_sha256=digest(Path(__file__)), identities=versions)
    with output.open("x", encoding="utf8", newline="\n") as stream:
        json.dump(result, stream, indent=2)
    print(output.name, "OK")


if __name__ == "__main__":
    main()
