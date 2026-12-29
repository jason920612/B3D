"""彙整兩平台的單次安裝量測，驗證產物、傳輸統計與用量取樣。"""
import argparse
from hashlib import file_digest
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs/game"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def summarize(path, platform, expected):
    record = json.loads(path.read_bytes())
    tool = expected["platforms"][platform]
    require(record["platform"] == platform + "-x64" and record["passed"] and
            record["release_id"] == expected["release_id"] and record["repository_stopped"] and
            record["updater_archive_sha256"] == tool["sha256"] and
            record["installer_sha256"] == tool["installer_sha256"], "environment")
    commands = {r["case"]: r for r in record["commands"]}
    require(len(commands) == len(record["commands"]) and set(record["products"]) == {"player", "editor"},
            "missing product or repeated case")
    index = json.loads((ROOT / ".runtime/m20/beacon/packages/index.json").read_bytes())
    old = json.loads((ROOT / ".runtime/m20/harbor/packages/index.json").read_bytes())
    require(old["release_id"] == record["previous_release_id"] and index["release_id"] == record["release_id"],
            "releases")
    for product, data in record["products"].items():
        def select(source):
            row, = [p for p in source["packages"] if p["platform"] == record["platform"] and p["product"] == product]
            return row
        package, previous = select(index), select(old)
        parts = package["chunks"]
        old_hashes = {c["sha256"] for c in previous["chunks"]}
        require(data["archive_bytes"] == package["size"] and data["archive_sha256"] == package["artifact_id"]
                and data["chunks"] == len(parts) and data["previous_reusable_bytes"] ==
                sum(c["size"] for c in parts if c["sha256"] in old_hashes) and
                data["previous_missing_bytes"] == package["size"] - data["previous_reusable_bytes"], product)
        cases = {"full": package["size"], "chunks_only": 0}
        if len(parts) > 1:
            cases["missing_last"] = parts[-1]["size"]
        for name, size in cases.items():
            measurement = data[name]
            command = commands.pop(product + "-" + name)
            response = command["response"]["result"]
            samples = command["samples_ms_cache_target_bytes"]
            transfer = response["transfer"]
            require(command["returncode"] == 0 and command["elapsed_ms"] == measurement["update_ms"] and
                    response["items"][0]["current"] == record["release_id"] and
                    transfer["artifact_id"] == package["artifact_id"] and
                    transfer["elapsed_ms"] == measurement["fetch_ms"] and
                    transfer["requests"] == measurement["package_requests"] and
                    size == measurement["downloaded_bytes"] == transfer["downloaded_bytes"] and
                    measurement["reused_bytes"] == transfer["reused_bytes"] == package["size"] - size and
                    measurement["samples"] == len(samples) and
                    measurement["cache_final_bytes"] == samples[-1][1] and
                    measurement["install_final_bytes"] == samples[-1][2] and
                    measurement["install_max_observed_bytes"] == max(s[2] for s in samples) and
                    measurement["combined_max_observed_bytes"] == max(s[1]+s[2] for s in samples), name)
        for name in ("first", "second"):
            command = commands.pop(product + "-" + name)
            require(command["returncode"] == 0 and
                    data["full"][name + "_capabilities_ms"] == command["elapsed_ms"], name)
    require(not commands, "unexpected case")
    result = {key: record[key] for key in ("host", "previous_release_id", "updater_archive_sha256", "products")}
    with path.open("rb") as source:
        result["report_sha256"] = file_digest(source, "sha256").hexdigest()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("windows", type=Path)
    parser.add_argument("linux", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    evidence = json.loads((DOCS / "M20_UPDATE_RESULTS.json").read_bytes())
    result = dict(scope="single local HTTPS run, observed logical bytes, no OS cache flush or public release",
                  release_id=evidence["release_id"],
                  windows=summarize(args.windows, "windows", evidence),
                  linux=summarize(args.linux, "linux", evidence))
    path = DOCS / "M20_COST.json"
    if args.write:
        path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf8", newline="\n")
    require(result == json.loads(path.read_bytes()), "summary")
    print(path.name, "OK")


if __name__ == "__main__":
    main()
