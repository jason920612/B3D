"""Test optional delta updates through the real CLI, native installer and player."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from check_m20_update import PLATFORM, PROJECT, SUFFIX, check, digest, run

sys.path.insert(0, str(PROJECT))
from b3d import m20_delta
from m20_delta_fixture import repository


def player(folder, expected):
    path = folder / "index.json"
    check(digest(path) == expected, "Unexpected index")
    index = json.loads(path.read_bytes())
    row, = [p for p in index["packages"] if p["platform"] == PLATFORM and p["product"] == "player"]
    check(row["filename"] == "b3d-player-" + PLATFORM + (".zip" if SUFFIX else ".tar.gz"), "Player name")
    check(digest(folder / row["filename"]) == row["artifact_id"], "Player package mismatch")
    return dict(release=index["release_id"], index=expected, row=row)


def installed_files(folder, row):
    path = folder / "manifest.json"
    check(digest(path) == row["manifest_digest"], "Player manifest mismatch")
    files = {f["path"]: f["sha256"] for f in json.loads(path.read_bytes())["files"]}
    for name in ("b3d-install", "b3d-player"):
        check(digest(folder / (name + SUFFIX)) == files[name + SUFFIX], name + " digest")
    return files


def exercise(case, home, repo, old, new, installer, pin):
    cache = home / "cache"
    target = home / "海岸 安裝"
    state = target / ".b3d-install/state.json"
    original, advanced = home / "原始.json", home / "新版.json"
    report = dict(case=case, commands=[])
    previous = old["row"]["artifact_id"]
    current = new["row"]["artifact_id"]
    prior_package, new_package = (cache / "archives" / key for key in (previous, current))

    def command(label, argv, *, request=None, success=True, cwd=home):
        detail = {"commands": []}
        code, reply = run(detail, label, argv, stdin=request, cwd=cwd)
        report["commands"].append(dict(case=label, returncode=code))
        check((code == 0) == success, (case, label, code, reply.get("error", {}).get("code")))
        return reply

    def update(source, desired):
        start = len(repo["requests"])
        args = [sys.executable, "-B", "-m", "b3d.m20_update", "update",
                "--repository", repo[source], "--root", repo["root"],
                "--root-sha256", digest(repo["root"]), "--cache", cache,
                "--product", "player", "--installer", installer, "--installer-sha256", pin,
                "--expected-release-id", "none" if source == "prior" else old["release"],
                "--release-id", desired["release"], "--idempotency-key", case + "-" + source,
                "--target", target]
        if source != "prior":
            args += ["--delta-base-sha256", previous]
        reply = command(source, args, success=source != "invalid", cwd=PROJECT)
        requests = repo["requests"][start:]
        check(requests and all(r["repo"] == source for r in requests), "Repository routing")
        if source == "invalid":
            check(not reply["success"] and reply["error"]["code"] == "PERMISSION_DENIED",
                  "Invalid trust metadata was not rejected")
            check(not any(r["path"].startswith("/targets/") for r in requests), "Unexpected target download")
            report["denied"] = dict(code=reply["error"]["code"], target_requests=0)
            return
        result = reply["result"]
        row = desired["row"]
        check(result["release_id"] == desired["release"] and result["index_sha256"] == desired["index"]
              and result["installer_sha256"] == pin, "Selected package or installer changed")
        check(result["trust"]["target_sha256"] == row["artifact_id"]
              and result["trust"]["target_length"] == row["size"], "TUF package authorization")
        archive = cache / "archives" / row["artifact_id"]
        check(archive.stat().st_size == row["size"] and digest(archive) == row["artifact_id"],
              "Reassembled archive differs from authorized full package")
        if source == "current":
            transfer = result["transfer"]
            payloads = [r for r in requests if r["path"].endswith("/" + current + "." + row["filename"])]
            deltas = [r for r in requests if r["path"].endswith("." + m20_delta.name(previous, current))]
            log = [dict(range=r["range"], status=r["status"]) for r in requests if r in payloads or r in deltas]
            check(transfer["requests"] == len(log) and transfer["request_log"] == log and
                  transfer["downloaded_bytes"] == sum(r["size"] for r in payloads + deltas),
                  "Transfer report differs from server observations")
            if case == "valid":
                check(transfer["mode"] == "delta" and len(deltas) == 1 and not payloads,
                      ("Expected delta only", transfer.get("delta")))
                check(transfer["delta"]["details"] == "verified" and
                      transfer["downloaded_bytes"] == deltas[0]["size"] < row["size"], "Delta size")
            else:
                check(transfer["mode"] in ("range", "full") and payloads and not deltas and
                      transfer["delta"]["details"] == "source_unavailable", "Expected full-package fallback")
            report["transfer"] = dict(mode=transfer["mode"], full_requests=len(payloads),
                                      delta_requests=len(deltas), archive_sha256=digest(archive),
                                      request_log=log,
                                      full_target_size=row["size"], downloaded_bytes=transfer["downloaded_bytes"],
                                      reason=transfer.get("delta", {}).get("details"))

    def native(action, label, expected):
        check(digest(installer) == pin, "Original installer changed")
        request = dict(protocol="1.0", request_id=label, operation="game.install." + action,
                       targets=[str(target)], parameters={})
        if action == "rollback":
            request.update(parameters=dict(expected_release_id=new["release"], release_id=old["release"]),
                           options=dict(idempotency_key=case + "-rollback"))
        reply = command(label, [installer, "--json"], request=request)
        check(reply["success"], label)
        if action == "inspect":
            item, = reply["result"]["items"]
            check(item["current"] == expected["release"] and item["recovery"] == "clean", label)
            versions = [old] if label in ("baseline", "unchanged") else [old, new]
            check(set(item["versions"]) == {v["release"] for v in versions}, "Installed versions")
            for version in versions:
                installed = item["versions"][version["release"]]
                check(installed["verified"] and installed["trusted_index_sha256"] == version["index"]
                      and installed["manifest_digest"] == version["row"]["manifest_digest"], label)
            folder = Path(item["path"]).resolve()
            check(folder.is_relative_to(target), "Unexpected player path")
            installed_files(folder, expected["row"])
            return folder / ("b3d-player" + SUFFIX)

    update("prior", old)
    baseline = native("inspect", "baseline", old)
    started = command("save", [baseline, "--headless", "--ticks", "300", "--save", original], success=False)
    check(started["tick"] == 300 and started["saved"] and started["policy"]["reason"] == "tick_budget",
          "Expected unfinished save")
    initial = digest(original)
    unchanged = digest(state)
    update("invalid", new)
    check(digest(state) == unchanged and digest(original) == initial and not new_package.exists()
          and not (cache / "staged" / current).exists(), "Failed trust check changed local state")
    check(native("inspect", "unchanged", old) == baseline, "Prior player changed")
    if case == "missing":
        prior_package.rename(home / "prior-backup")
    elif case == "damaged":
        # Alter a private cache copy only. Retain the length to test content validation.
        with prior_package.open("r+b") as f:
            first = f.read(1)[0]
            f.seek(0)
            f.write(bytes([first ^ 1]))
    update("current", new)
    upgraded = native("inspect", "upgraded", new)
    result = command("advance", [upgraded, "--headless", "--load", original, "--save", advanced])
    check(result["saved"] and result["loaded"] and result["observation"]["returned"]
          and result["policy"]["status"] == "completed", "Could not complete the new version")
    final = digest(advanced)
    check(digest(original) == initial and final != initial, "New and old saves were not separated")
    check(command("reopen", [upgraded, "--headless", "--load", advanced])["digest"] == result["digest"],
          "Reopening new save diverged")
    native("rollback", "rollback", old)
    check(native("inspect", "restored", old) == baseline, "Did not restore prior player")
    replay = command("resume", [baseline, "--headless", "--load", original])
    check(replay["loaded"] and replay["observation"]["returned"] and replay["policy"]["status"] == "completed",
          "Old save could not finish after rollback")
    check(digest(original) == initial and digest(advanced) == final, "Rollback altered a save")
    report["rollback"] = dict(release_id=old["release"], old_save_sha256=initial, new_save_sha256=final,
                              before_tick=started["tick"], new_tick=result["tick"], old_tick=replay["tick"],
                              new_digest=result["digest"], old_digest=replay["digest"])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("before", "after", "report"):
        parser.add_argument("--" + key, type=Path, required=True)
    for key in ("before-sha256", "after-sha256"):
        parser.add_argument("--" + key, required=True)
    args = parser.parse_args()
    before, after = args.before.resolve(), args.after.resolve()
    old, new = player(before, args.before_sha256), player(after, args.after_sha256)
    check(old["release"] != new["release"], "Expected two releases")
    folder = before.parent / "離線 測試" / PLATFORM / "player"
    files = installed_files(folder, old["row"])
    installer = folder / ("b3d-install" + SUFFIX)
    pin = files[installer.name]
    summary = dict(platform=PLATFORM, before=old["release"], after=new["release"],
                   before_sha256=old["index"], after_sha256=new["index"], installer_sha256=pin, cases=[])
    args.report.parent.mkdir(exist_ok=True, parents=True)
    with args.report.open("x", encoding="utf8") as out:
        with TemporaryDirectory(prefix="b3d-delta-") as tmp:
            base = Path(tmp).resolve()
            with repository(base, before, after, platform=PLATFORM, product="player") as repo:
                for case in ("valid", "missing", "damaged"):
                    home = base / ("install-" + case)
                    home.mkdir()
                    summary["cases"].append(exercise(case, home, repo, old, new, installer, pin))
                    print(PLATFORM, case, summary["cases"][-1]["transfer"], flush=True)
        json.dump(summary, out, indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()
