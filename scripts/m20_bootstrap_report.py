"""核對兩次本機測試、八份合併產物及對應的原生輸入，輸出可分享摘要。"""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from m20_bootstrap import PRODUCTS, inputs
from m20_compare import inventory
from m20_native_support import SYSTEMS, check, digest, read, save, verify_files


def bundles(root):
    path = root/"packages/index.json"
    rid, files = inventory(path)
    data = read(path)
    check(data["external_distribution"] is False, "expected local preview")
    return dict(release_id=rid, index_sha256=digest(path),
                artifacts={item["filename"]: item["artifact_id"] for item in data["packages"]}), files


def verify_probes(report, key, probe, sdk):
    evidence, tools = read(probe), read(sdk)
    package = tools["package"]
    check(package["product"] == "sdk" and package["platform"] == evidence["platform"] == key
          and report["artifacts"][package["filename"]] == package["artifact_id"], "wrong platform or SDK")
    check(report["release_id"] == evidence["release_id"] == tools["release_id"]
          and tools["passed"] is True and tools["clean_machine"] is False, "invalid SDK report")
    flags = {k: evidence[k] for k in ("replay_match", "resume_match", "example_preserved")}
    check(all(v is True for v in flags.values()) and evidence["commands"]
          and all((r.get("code") == 0 or r.get("expected_budget_stop") is True) and not r.get("error")
                  for r in evidence["commands"]), "failed product probe")
    return dict(probe=flags, sdk_passed=True, probe_sha256=digest(probe), sdk_sha256=digest(sdk))


def audit(args):
    source = inputs()
    result, merged = bundles(args.combined)
    check(len(merged) == 8, "expected eight packages")
    builds, payload, reports = {}, {}, {}
    for system in SYSTEMS:
        key = system+"-x64"
        folder = getattr(args, system)
        manifest = folder/"snapshot.json"
        ready = read(folder/"ready.json")
        check(read(manifest) == source and ready["snapshot_sha256"] == digest(manifest)
              and ready["platform"] == key, "source or platform mismatch")
        build = {role: read(folder/rel) for role, rel in (
            ("editor", system+"/compiled.json"), ("server", system+"-server/compiled.json"),
            ("support", system+"-support.json"))}
        check(all(row["snapshot_sha256"] == digest(manifest) for row in build.values()), key)
        builds[system] = build
        network = read(folder/(system+"-network.json"))
        for name, expected in build["server"]["binaries"].items():
            role = Path(name).stem.removeprefix("b3d-")
            check(network[role+"_sha256"] == expected, "wrong network executable")
        release = folder/"release"
        report, original = bundles(release)
        probe = release/"evidence"/key/"probe.json"
        sdk = release/"sdk/report.json"
        rid = report["release_id"]
        check(rid == ready["release_id"], "stage does not match individual release")
        packages = read(release/"packages/index.json")["packages"]
        check(len(packages) == 4 and {p["product"] for p in packages} == PRODUCTS, key)
        changes = {}
        for row in packages:
            name = row["filename"]
            check(row["platform"] == key, "wrong platform")
            old, new = original[name], merged[name]
            changed = sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
            check(all(k.startswith("notices/") for k in changed), ("payload changed", name, changed))
            changes[name] = changed
            payload[system, row["product"]] = {k: v["sha256"] for k, v in new.items()}
        env = read(folder/"tools.json")
        reports[key] = dict(**report, **verify_probes(report, key, probe, sdk),
            snapshot_sha256=digest(manifest), tools=dict(python=env["python"].split()[0], cmake=env["cmake"]),
            network_sha256=digest(folder/(system+"-network.json")), notice_changes=changes)
        if args.recheck:
            target = args.recheck/key
            result.setdefault("rechecked", {})[key] = verify_probes(
                result, key, target/"probe.json", target/"report.json")
    verify_files(builds, payload, source)
    return dict(scope="local Windows x64 and Linux x64, no previous candidate",
                external_distribution=False, clean_machine=False, sources=len(source),
                sorted_source_sha256=sha256(json.dumps(source, sort_keys=True).encode()).hexdigest(),
                platforms=reports, combined=result, payloads_identical=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (*SYSTEMS, "combined", "output"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--recheck", type=Path, help="Combined probe.json and SDK report.json per platform")
    options = parser.parse_args()
    save(options.output, audit(options))
