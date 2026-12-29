"""Cross-check the portable management archives with their local test records."""
import argparse
import hashlib
import json
from pathlib import Path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(condition, label):
    if not condition:
        raise ValueError(label)


def summary(packages, evidence):
    manifest = json.loads((packages / "manifest.json").read_bytes())
    check(manifest["external_distribution"] is False, "Expected local preview")
    report = {"scope": "local preview on Windows and WSL Ubuntu", "external_distribution": False,
              "limitations": ["same server executable in compatible builds", "managed admission only",
                              "no clean hosts or physical power loss"], "platforms": {}}
    for system, extension in (("windows", "zip"), ("linux", "tar.gz")):
        archive = packages / f"b3d-handover-{system}-x64.{extension}"
        product = manifest["products"][archive.name]
        check(digest(archive) == product["sha256"] and archive.stat().st_size == product["size"], archive)
        hashes = {}
        records = []
        for kind in ("handover", "faults", "peer"):
            path = evidence / f"{kind}-{system}.json"
            data = json.loads(path.read_bytes())
            check(data["passed"] and data["frozen"] and data["capabilities"]["platform"] == system + "-x64"
                  and data["controller_sha256"] == product["executable_sha256"], path)
            hashes[path.name] = digest(path)
            records.append(data)
        main, fault, peer = records
        check(main["ticks"] == {"island": 3, "control": 0} and main["same_world_states"]
              and main["after_resume"] == {"island": 4, "control": 0} and main["closed_seq"] == 3
              and main["generation"] == [1, 2] and main["bad_pin"] == "PERMISSION_DENIED"
              and main["incompatible"] == main["stale_session"] == "REVISION_CONFLICT", "handover")
        killed, = [c for c in fault["commands"] if c.get("interruption") == "controller-process-killed"]
        check(killed["frozen"] and killed["returncode"] != 0 and "east" in killed["active_before_interrupt"]
              and fault["resumed_tick"] == 8 and fault["continued_old_session"]["closed_seq"] == 1
              and fault["mismatch"] == "REVISION_CONFLICT" and fault["python_fault_helper_calls"] == 1
              and all(case["ticks"] == {"east": 7, "west": 0} for case in fault["cases"]), "faults")
        before, after = peer["sessions"]
        check(before["release_id"] != after["release_id"] and before["server_sha256"] == after["server_sha256"]
              and after["native_client"][0]["response"]["result"]["items"][0]["closed_seq"] == 1,
              "native peer")
        report["platforms"][system + "-x64"] = dict(
            archive=archive.name, product=product, evidence_sha256=hashes,
            managed_ticks=main["ticks"], resumed_ticks=main["after_resume"],
            incompatible=fault["mismatch"], recovery_tick=fault["resumed_tick"],
            interrupted_active_worlds=killed["active_before_interrupt"],
            frozen_calls=len(main["commands"]) + fault["frozen_calls"] + len(peer["commands"]),
            python_rejection_injections=fault["python_fault_helper_calls"],
            server_sha256=before["server_sha256"], client_sha256=peer["client_sha256"],
            releases=[before["release_id"], after["release_id"]], native_peer_closed_seq=1)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packages", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    result = summary(args.packages, args.evidence)
    with args.report.open("x", encoding="utf-8") as out:
        json.dump(result, out, indent=2)
        out.write("\n")
