"""Cross-check real HTTP payloads against the portable CLI, including the player test stream."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs/game"
MATRIX = ROOT / "scripts/check_m20_headland_delta.py"
# The original reports predate migration of the CLI into scripts/.
ORIGINAL = "87c5da7857b57bc42edb82eb930dbe096f3832374b055271892e474c21ba9f90"
ROLES = {"editor", "player", "server", "sdk"}
BEFORE = "d702db2bdd1f473465dfa40c87e0f652d4307464e62eaf9384811cba8fca5923"
KIT = "e34c801ac91036e20a48557edfafecddc6e8e381c285e042ba76075cafe3ee87"


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def data(path, expected=None):
    raw = path.read_bytes()
    if expected:
        check(sha256(raw).hexdigest() == expected, path)
    return json.loads(raw)


def compact(args):
    folder = args.m20_root / "headland-delta"
    old = data(args.m20_root / "seawall/packages/index.json", BEFORE)
    new = data(args.m20_root / "headland/packages/index.json", args.after_pin)
    kit = data(args.m20_root / "delta-portable-5190ee4c/archives/manifest.json", KIT)
    player_path = args.player_report
    player = data(player_path) if not args.partial else None
    result = dict(scope="Local HTTP loopback, transient TUF signing, Windows and WSL2",
                  external_distribution=False, source_index_sha256=BEFORE, target_index_sha256=args.after_pin,
                  source=old["release_id"], target=new["release_id"], platforms={}, evidence={},
                  full_bytes=0, delta_bytes=0, reused_fixed_blocks=0, total_fixed_blocks=0,
                  portable_verified=0, kit_manifest_sha256=KIT)
    if player:
        check(player["indexes"]["seawall"]["index_sha256"] == BEFORE and
              player["indexes"]["headland"]["index_sha256"] == args.after_pin, "player indices")
        result["evidence"][player_path.name] = digest(player_path)
    source_digest = digest(MATRIX)
    if args.batch == "headland" and data(folder / "headland-windows-transport.json")["script_sha256"] == ORIGINAL:
        original = folder / "matrix.py"
        if original.exists():
            check(digest(original) == ORIGINAL, "original matrix.py")
        source_digest = ORIGINAL
        result["evidence"]["matrix.py"] = ORIGINAL
    else:
        result["evidence"][MATRIX.name] = source_digest
    for system in ("windows", "linux"):
        platform = system + "-x64"
        package_name = "b3d-update-" + platform + (".zip" if system == "windows" else ".tar.gz")
        updater = kit["products"][package_name]
        pair = {}
        for mode in ("transport", "portable"):
            path = folder / f"{args.batch}-{system}-{mode}.json"
            pair[mode] = report = data(path)
            check(report["platform"] == platform and report["passed"]
                  and report["script_sha256"] == source_digest and report["before_pin"] == BEFORE
                  and report["after_pin"] == args.after_pin, path)
            result["evidence"][path.name] = digest(path)
        wire, portable = pair["transport"], pair["portable"]
        check(set(wire["products"]) == ROLES and set(portable["products"]) == ROLES - {"player"}, "matrix")
        check(portable["bundle"] == updater, "standalone updater")
        failures = wire["fallback"]
        check(failures["bad_auth"] == dict(reason="PERMISSION_DENIED", published=False, target_requests=0)
              and not failures["both_damaged"]["published"]
              and failures["both_damaged"]["reason"] == "INTEGRITY_ERROR", "fail closed")
        summary = dict(host=wire["host"], bundle=updater, installer_sha256=portable["installer_sha256"],
                       products={}, rejected_primary=failures["bad_auth"]["reason"],
                       rejected_both=failures["both_damaged"]["reason"], sdk_fallback={})
        for case in ("damaged", "missing", "invalid_recipe"):
            sample = failures[case]
            check(sample["byte_equal"] and sample["mode"] == "range" and
                  sample["target_sha256"] == wire["products"]["sdk"]["original"]["target_sha256"], case)
            summary["sdk_fallback"][case] = dict(payload_bytes=sample["target_bytes"],
                                                  reason=sample["transfer"]["details"])
        for product in sorted(ROLES):
            def row(index):
                entry, = [r for r in index["packages"] if r["product"] == product and r["platform"] == platform]
                return entry
            previous, target = row(old), row(new)
            full = wire["products"][product]["original"]
            delta = wire["products"][product]["delta"]
            for report in (full, delta):
                check(report["byte_equal"] and report["target_sha256"] == target["artifact_id"]
                      and report["previous_sha256"] == previous["artifact_id"]
                      and report["target_bytes"] == sum(r["size"] for r in report["observed_requests"]), product)
            check(full["target_bytes"] == target["size"] > delta["target_bytes"]
                  and delta["mode"] == "delta" and delta["transfer"]["details"] == "verified", product)
            req, = delta["observed_requests"]
            delta_digest = Path(req["path"]).name.split(".", 1)[0]
            previous_blocks = {c["sha256"] for c in previous["chunks"]}
            matches = sum(c["sha256"] in previous_blocks for c in target["chunks"])
            match = dict(archive_sha256=target["artifact_id"], full_bytes=target["size"],
                         delta_bytes=delta["target_bytes"], delta_sha256=delta_digest,
                         reused_fixed_blocks=matches, total_fixed_blocks=len(target["chunks"]))
            for field in ("full_bytes", "delta_bytes", "reused_fixed_blocks", "total_fixed_blocks"):
                result[field] += match[field]
            if product == "player" and player:
                deployed = player["platforms"][platform]["delta"]
                valid = deployed["cases"]["valid"]["transfer"]
                check(deployed["bundle"] == updater and
                      valid["archive_sha256"] == target["artifact_id"] and valid["delta_requests"] == 1 and
                      valid["downloaded_bytes"] == delta["target_bytes"] and not valid["full_requests"],
                      "portable player")
                for case in ("valid", "missing", "damaged"):
                    rollback = deployed["cases"][case]["rollback"]
                    check(rollback["release_id"] == old["release_id"] and
                          rollback["old_tick"] == rollback["new_tick"] == rollback["reverse_tick"] == 5207 and
                          rollback["old_digest"] == rollback["new_digest"] == rollback["reverse_digest"],
                          "player rollback")
                match["rollback_tick"] = rollback["old_tick"]
                result["portable_verified"] += 1
            elif product != "player":
                deployed = portable["products"][product]
                check(deployed["before"] == old["release_id"] and deployed["after"] == new["release_id"]
                      and deployed["rejected"]["target_requests"] == 0 and
                      deployed["restored"] == deployed["baseline"] and
                      deployed["current"]["transferred"] == delta["target_bytes"] and
                      deployed["current"]["requests"] == delta["observed_requests"] and
                      deployed["updated"]["release_id"] == new["release_id"] and
                      deployed["restored"]["release_id"] == old["release_id"] and
                      deployed["current"]["byte_equal"], "portable " + product)
                match["restored_executable_sha256"] = deployed["restored"]["executable_sha256"]
                match["installed_executable_sha256"] = deployed["updated"]["executable_sha256"]
                result["portable_verified"] += 1
            summary["products"][product] = match
        result["platforms"][platform] = summary
    check(result["portable_verified"] == (6 if args.partial else 8), "portable coverage")
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--after-pin", default="8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975")
    ap.add_argument("--m20-root", type=Path, default=ROOT / ".runtime/m20")
    ap.add_argument("--player-report", type=Path, default=DOCS / "M20_HEADLAND_UPDATE.json")
    ap.add_argument("--summary", type=Path, default=DOCS / "M20_HEADLAND_DELTA.json")
    ap.add_argument("--batch", default="headland")
    ap.add_argument("--partial", action="store_true", help="check six non-player products before player report")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    if not re.fullmatch("[a-zA-Z0-9_-]{1,48}", args.batch):
        ap.error("invalid batch")
    summary = compact(args)
    path = args.summary
    if args.write and not args.partial:
        path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf8", newline="\n")
    if not args.partial:
        check(data(path) == summary, "published summary mismatch")
    print(summary["full_bytes"], summary["delta_bytes"], summary["portable_verified"])
    print("saved", round(100 * (1-summary["delta_bytes"]/summary["full_bytes"]), 2))
    for platform, row in summary["platforms"].items():
        for name, values in row["products"].items():
            print(platform, name, values["full_bytes"], values["delta_bytes"])
