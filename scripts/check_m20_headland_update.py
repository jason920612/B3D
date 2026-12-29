"""Run the Seawall to Headland offline player checks with a pinned standalone updater."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path.cwd() / "scripts"))
from check_m20_delta_install import PLATFORM, SUFFIX, check, digest, run, player, installed_files, repository, m20_delta
from check_m20_delta_portable import unpack

OLD = "d702db2bdd1f473465dfa40c87e0f652d4307464e62eaf9384811cba8fca5923"
KIT = "e34c801ac91036e20a48557edfafecddc6e8e381c285e042ba76075cafe3ee87"
MAP = "e3f438c2f8c1de12fa8ad3a17ddcb5402128d4ca113cbf39b5d3e899cbadf261"


def exercise(case, home, repo, old, new, installer, pin, updater, export):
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
        args = [updater, "update",
                "--repository", repo[source], "--root", repo["root"],
                "--root-sha256", digest(repo["root"]), "--cache", cache,
                "--product", "player", "--installer", installer, "--installer-sha256", pin,
                "--expected-release-id", "none" if source == "prior" else old["release"],
                "--release-id", desired["release"], "--idempotency-key", case + "-" + source,
                "--target", target]
        if source != "prior":
            args += ["--delta-base-sha256", previous]
        reply = command(source, args, success=source != "invalid")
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

    def drive(player_path, label, src, dest, steps, version):
        args = [player_path, "--headless", "--ticks", steps, "--save", dest]
        if src:
            args += ["--load", src]
        reply = command(label, args, success=False)
        check(reply["saved"] and reply["loaded"] == bool(src)
              and reply["policy"]["reason"] == "tick_budget", label)
        check((reply.get("island") or {}).get("content_sha256") == version, label + " map")
        raw = json.loads(dest.read_bytes())
        check(raw["format"] == "island.save.2", label + " format")
        saved = raw["sections"]
        actor = saved["actors"]
        quest = saved["quest"]
        car = actor["car_position_m"]
        check(300 < car[0] < 345 and abs(car[1]-32) < .01 and actor["position_m"] == car,
              label + " road crossing")
        check(actor["driving"] and actor["driver"] == actor["player_id"] == actor["fuse_owner"] == "p1"
              and quest["stage"] == "equipped" and quest["rewards"] == 0
              and quest["fuses"] == 1, label + " actor or inventory")
        fields = dict(tick=reply["tick"], world_id=saved["world"]["world_id"],
                      scenario_id=saved["world"]["scenario_id"], stage=quest["stage"], driver=actor["driver"],
                      position_m=car, velocity=saved["simulation"]["car_velocity"], fuses=quest["fuses"],
                      reward_count=quest["rewards"], digest=reply["digest"])
        check(fields["tick"] == saved["world"]["tick"], label + " tick")
        report.setdefault("transit", {})[label] = dict(fields, map_sha256=version, save_sha256=digest(dest))
        return fields

    update("prior", old)
    baseline = native("inspect", "baseline", old)
    started = drive(baseline, "save", None, original, 1400, None)
    city = home / "city.json"
    control = drive(baseline, "control", original, home / "control.json", 1, None)
    check(started["tick"] == 1400 and control["tick"] == 1401, "Baseline tick")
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
    probe = drive(upgraded, "crossing", original, city, 1, MAP)
    check(probe == control, ("Crossing changed", control, probe))
    city_sha = digest(city)
    metadata = command("map", [upgraded, "--capabilities"])["island"]
    check(metadata["content_sha256"] == MAP and metadata["format"] == "island.relight.v1"
          and metadata["road_length_m"] == 600, "Cooked map source")
    report["map"] = dict(content_sha256=MAP, format=metadata["format"], road_collider=metadata["road_collider"])
    result = command("advance", [upgraded, "--headless", "--load", original, "--save", advanced])
    check(result["saved"] and result["loaded"] and result["observation"]["returned"]
          and result["policy"]["status"] == "completed", "Could not complete the new version")
    check(result["island"]["content_sha256"] == MAP and result["observation"]["rewards"] == 1,
          "New map or award")
    final = digest(advanced)
    check(digest(original) == initial and final != initial, "New and old saves were not separated")
    check(command("reopen", [upgraded, "--headless", "--load", advanced])["digest"] == result["digest"],
          "Reopening new save diverged")
    native("rollback", "rollback", old)
    check(native("inspect", "restored", old) == baseline, "Did not restore prior player")
    opposite = command("load_headland_save", [baseline, "--headless", "--load", city])
    check(opposite["loaded"] and opposite["observation"]["returned"]
          and opposite["observation"]["rewards"] == 1 and digest(city) == city_sha,
          "Headland save read on restored Seawall")
    replay = command("resume", [baseline, "--headless", "--load", original])
    check(replay["loaded"] and replay["observation"]["returned"] and replay["policy"]["status"] == "completed",
          "Old save could not finish after rollback")
    check(digest(original) == initial and digest(advanced) == final, "Rollback altered a save")
    check("island" not in replay and replay["observation"]["rewards"] == 1, "Original map or award")
    report["rollback"] = dict(reverse_digest=opposite["digest"], reverse_tick=opposite["tick"],
                              release_id=old["release"], old_save_sha256=initial, new_save_sha256=final,
                              before_tick=started["tick"], new_tick=result["tick"], old_tick=replay["tick"],
                              new_digest=result["digest"], old_digest=replay["digest"])
    if case == "valid" and export:
        with export.open("xb") as f:
            f.write(original.read_bytes())
        check(digest(export) == initial, "Saved frame input changed")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("before", "after", "kit", "report"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--after-sha256", required=True)
    parser.add_argument("--export", type=Path, help="Optional new path to retain Seawall's in-car save")
    args = parser.parse_args()
    before, after = args.before.resolve(), args.after.resolve()
    old, new = player(before, OLD), player(after, args.after_sha256)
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
            check(digest(args.kit / "manifest.json") == KIT, "Updater manifest pin")
            updater, bundle = unpack(args.kit, base)
            code, caps = run({"commands": []}, "capabilities", [updater, "capabilities"], cwd=base)
            check(code == 0 and caps["result"]["optional_delta"] == "--delta-base-sha256",
                  "Portable updater capability")
            summary.update(bundle=bundle, manifest_sha256=KIT)
            with repository(base, before, after, platform=PLATFORM, product="player") as repo:
                for case in ("valid", "missing", "damaged"):
                    home = base / ("install-" + case)
                    home.mkdir()
                    summary["cases"].append(exercise(case, home, repo, old, new, installer, pin, updater, args.export))
                    print(PLATFORM, case, summary["cases"][-1]["transfer"], flush=True)
        json.dump(summary, out, indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()
