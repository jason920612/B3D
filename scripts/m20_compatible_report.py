"""核對隔離專服的來源、兩個交付包與兩平台往返交接證據。"""
import argparse
import hashlib
import json
from pathlib import Path
import re

from m20_compatible_source import BASE, ENTRY


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def network_id(path):
    ids = set(re.findall(r'B3D_NET_BUILD=\\?"([0-9a-f]{64})', path.read_text(encoding="utf-8")))
    if len(ids) != 1:
        raise ValueError(f"Missing or ambiguous network build fingerprint in {path}")
    return ids.pop()


def summarize(root):
    original = json.loads((BASE / "sources.json").read_bytes())
    changed = {name: sha(root / "src" / name) for name, expected in original.items()
               if sha(root / "src" / name) != expected}
    if list(changed) != [ENTRY]:
        raise ValueError("Unexpected source changes")
    package = root / "candidate/packages"
    index = json.loads((package / "index.json").read_bytes())
    records = json.loads((root / "candidate/compatibility.json").read_bytes())
    if (not records["passed"] or records["index_sha256"] != sha(package / "index.json")
            or records["release_id"] != index["release_id"] or index["external_distribution"]):
        raise ValueError("Candidate mismatch")
    output = {"scope": "local Windows and WSL compatible diagnostic build",
              "external_distribution": False, "release_id": index["release_id"],
              "index_sha256": records["index_sha256"], "sources": len(original),
              "inventory_sha256": sha(BASE / "sources.json"), "changed": changed,
              "handshake": index["compatibility"]["network"], "platforms": {}}
    for system, subdir, extension in (("windows", "win", ".exe"), ("linux", "linux", "")):
        platform = system + "-x64"
        report_file = root / ("handover-" + system + ".json")
        report = json.loads(report_file.read_bytes())
        package_row, = [p for p in index["packages"] if p["platform"] == platform]
        row = records["platforms"][system]
        old = row["previous_server"]
        new = row["files"]["b3d-server" + extension]
        fingerprint = network_id(BASE / ("build-" + subdir) / "build.ninja")
        diagnostic = [r["returncode"] for r in report["diagnostics"]]
        sessions = report["native_sessions"]
        if (network_id(root / system / "build.ninja") != fingerprint
                or sha(package / package_row["filename"]) != row["archive"]
                or report["destination_pin"] != output["index_sha256"]
                or report["source_pin"] != records["previous_index_sha256"]
                or report["destination_release_id"] != output["release_id"]
                or report["source_release_id"] != row["previous_release"]
                or report["handshake"] != output["handshake"] or not report["passed"]
                or not report["frozen"] or report["platform"] != platform
                or old == new or [s["server_sha256"] for s in sessions] != [old, new, old]
                or diagnostic != [0, 0, 5, 0] or report["generations"] != [1, 2, 3]
                or report["ticks"] != [{"island": n, "control": 0} for n in (2, 3, 4)]):
            raise ValueError(f"{platform} evidence mismatch")
        output["platforms"][platform] = dict(
            original_release_id=row["previous_release"], controller_sha256=report["controller_sha256"],
            client_sha256=report["client_sha256"], network_build=fingerprint,
            server_sha256=[old, new, old], package_sha256=row["archive"],
            checkpoint_sha256=report["preserved_old_checkpoint"], ticks=report["ticks"],
            generations=report["generations"], quest=report["quest"],
            diagnostic_return_codes=diagnostic, controller_calls=len(report["commands"]),
            client_calls=sum(len(s["calls"]) for s in sessions), report_sha256=sha(report_file))
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    result = summarize(args.root)
    with args.report.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
