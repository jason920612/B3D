"""Check the archived standalone delta updater with a real installed player and save."""
import argparse
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import zipfile

from check_m20_delta_install import PLATFORM, SUFFIX, check, digest, installed_files, player, repository, run


def unpack(kit, home):
    name = "b3d-update-" + PLATFORM + (".zip" if SUFFIX else ".tar.gz")
    manifest = json.loads((kit / "manifest.json").read_bytes())
    row = manifest["products"][name]
    apk = kit / name
    check(manifest["external_distribution"] is False and digest(apk) == row["sha256"], name)
    if SUFFIX:
        with zipfile.ZipFile(apk) as package:
            package.extractall(home)
    else:
        with tarfile.open(apk) as package:
            package.extractall(home, filter="data")
    folder = home / "b3d-update"
    meta = json.loads((folder / "build.json").read_bytes())
    for path, expected in meta["files"].items():
        check(digest(folder / path) == expected, path)
    exe = folder / ("b3d-update" + SUFFIX)
    check(meta["passed"] and digest(exe) == row["executable_sha256"] == meta["executable_sha256"], name)
    return exe, row


def verify(args, home):
    exe, bundle = unpack(args.kit, home)
    old, new = player(args.before, args.before_pin), player(args.after, args.after_pin)
    folder = args.before.parent / "離線 測試" / PLATFORM / "player"
    installer = folder / ("b3d-install" + SUFFIX)
    pin = installed_files(folder, old["row"])[installer.name]
    cache, target = home / "cache", home / "海岸 安裝"
    summary = dict(platform=PLATFORM, bundle=bundle, before=old["release"], after=new["release"],
                   installer_sha256=pin, commands=[])

    def command(label, argv, request=None, ok=True):
        code, response = run({"commands": []}, label, argv, stdin=request, cwd=home)
        summary["commands"].append([label, code])
        check((code == 0) == ok, (label, code, response.get("error")))
        return response

    def inspect(label, expected):
        query = dict(protocol="1.0", request_id=label, operation="game.install.inspect",
                     targets=[str(target)], parameters={})
        item, = command(label, [installer, "--json"], query)["result"]["items"]
        check(item["current"] == expected["release"] and item["recovery"] == "clean", label)
        current = item["versions"][expected["release"]]
        check(current["verified"] and current["trusted_index_sha256"] == expected["index"], label)
        path = Path(current["path"])
        installed_files(path, expected["row"])
        return path / ("b3d-player" + SUFFIX)

    check(command("capabilities", [exe, "capabilities"])["result"]["optional_delta"] ==
          "--delta-base-sha256", "delta capability")
    save, latest = home / "old.json", home / "new.json"
    with repository(home, args.before, args.after, platform=PLATFORM, product="player") as repo:
        def update(label, release):
            previous = label == "prior"
            argv = [exe, "update", "--repository", repo[label], "--root", repo["root"],
                    "--root-sha256", digest(repo["root"]), "--cache", cache, "--target", target,
                    "--installer", installer, "--installer-sha256", pin, "--product", "player",
                    "--idempotency-key", label, "--release-id", release["release"],
                    "--expected-release-id", "none" if previous else old["release"]]
            if not previous:
                argv.extend(["--delta-base-sha256", old["row"]["artifact_id"]])
            first = len(repo["requests"])
            reply = command(label, argv, ok=label != "invalid")
            logs = repo["requests"][first:]
            if label == "invalid":
                check(reply["error"]["code"] == "PERMISSION_DENIED" and
                      all(x["path"].startswith("/metadata/") for x in logs), "authorization")
                return
            result = reply["result"]
            record = release["row"]
            check(result["release_id"] == release["release"] and result["index_sha256"] == release["index"]
                  and digest(cache / "archives" / record["artifact_id"]) == record["artifact_id"], label)
            if not previous:
                transfer = result["transfer"]
                package, = [x for x in logs if x["path"].startswith("/targets/") and
                            not x["path"].endswith(".index.json")]
                check(transfer["mode"] == "delta" and ".b3d-delta-" in package["path"] and
                      transfer["downloaded_bytes"] == package["size"] < record["size"], transfer)
                summary.update(downloaded_bytes=package["size"], full_bytes=record["size"],
                               target_sha256=record["artifact_id"], delta_requests=1, full_requests=0)

        update("prior", old)
        original = inspect("baseline", old)
        start = command("save", [original, "--headless", "--ticks", "300", "--save", save], ok=False)
        check(start["tick"] == 300 and start["saved"], start)
        first_save = digest(save)
        update("invalid", new)
        check(inspect("unchanged", old) == original and digest(save) == first_save, "rejection")
        update("current", new)
    updated = inspect("updated", new)
    game = command("finish", [updated, "--headless", "--load", save, "--save", latest])
    latest_hash = digest(latest)
    request = dict(protocol="1.0", request_id="restore", operation="game.install.rollback",
                   targets=[str(target)], options=dict(idempotency_key="rollback"),
                   parameters=dict(expected_release_id=new["release"], release_id=old["release"]))
    command("rollback", [installer, "--json"], request)
    check(inspect("restored", old) == original, "previous installation")
    replay = command("replay", [original, "--headless", "--load", save])
    check(digest(save) == first_save and digest(latest) == latest_hash and first_save != latest_hash, "saves")
    check(all(x["loaded"] and x["observation"]["returned"] and x["policy"]["status"] == "completed"
              for x in (game, replay)), "completion")
    summary.update(passed=True, previous_save=first_save, new_save=latest_hash, new_tick=game["tick"],
                   rollback_tick=replay["tick"], new_digest=game["digest"], rollback_digest=replay["digest"])
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("before", "after", "kit", "report"):
        parser.add_argument("--" + name, type=lambda p: Path(p).resolve(), required=True)
    for name in ("before-pin", "after-pin"):
        parser.add_argument("--" + name, required=True)
    options = parser.parse_args()
    with TemporaryDirectory(prefix="b3d-b-") as scratch:
        outcome = verify(options, Path(scratch).resolve())
    with options.report.open("x", encoding="utf8") as output:
        json.dump(outcome, output, indent=2)
    print(outcome["platform"], outcome["downloaded_bytes"], outcome["full_bytes"], outcome["rollback_tick"])
