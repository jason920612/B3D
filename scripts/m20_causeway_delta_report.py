"""Verify the isolated Causeway transfer and portable rollback records against both package indexes."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent if HERE.name == "scripts" else HERE.parents[2]
BEFORE = "8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975"
KIT = "e34c801ac91036e20a48557edfafecddc6e8e381c285e042ba76075cafe3ee87"
PRODUCTS = {"editor", "server", "player", "sdk"}


def check(value, message):
    if not value:
        raise ValueError(message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path, pin=None):
    raw = path.read_bytes()
    check(not pin or sha256(raw).hexdigest() == pin, path.name)
    return json.loads(raw)


def world_files(index, role):
    if role in ("sdk", "server"):
        return {}
    return {"worlds/" + sha256(name.encode()).hexdigest() + ".json": info["content_sha256"]
            for name, info in index["worlds"].items() if name != "coast"}


def verify_case(old, new, platform, product, wire, case):
    def entry(source):
        row, = [r for r in source["packages"] if r["product"] == product and r["platform"] == platform]
        inventory = case["inventories"][source["release_id"]]
        check(inventory["manifest_sha256"] == row["manifest_digest"] and
              inventory["worlds"] == sorted(source["worlds"]) and inventory["files"] == world_files(source, product),
              "Installed contents")
        return row

    before, after = entry(old), entry(new)
    full, delta = wire["original"], wire["delta"]
    for sample in (full, delta):
        check(sample["byte_equal"] and sample["previous_sha256"] == before["artifact_id"] and
              sample["target_sha256"] == after["artifact_id"] and
              sample["target_bytes"] == sum(r["size"] for r in sample["observed_requests"]), "Transfer bytes")
    request, = delta["observed_requests"]
    check(delta["mode"] == "delta" and delta["transfer"]["details"] == "verified" and
          delta["target_bytes"] < full["target_bytes"] == after["size"], "Delta transfer")
    check(case["prior"]["expected_sha256"] == before["artifact_id"] and case["prior"]["byte_equal"] and
          case["current"]["byte_equal"] and case["current"]["expected_sha256"] == after["artifact_id"] and
          case["current"]["requests"] == [request] and case["current"]["transferred"] == delta["target_bytes"] and
          case["rejected"] == dict(code="PERMISSION_DENIED", target_requests=0), "Binary evidence")
    check(case["baseline"] == case["restored"] and case["restored"]["release_id"] == old["release_id"] and
          case["updated"]["release_id"] == new["release_id"] and
          case["updated"]["recovery"] == case["restored"]["recovery"] == "clean", "Rollback")
    prior = {r["sha256"] for r in before["chunks"]}
    output = dict(commands=len(case["commands"]), transfer_bytes=delta["target_bytes"],
                  full_bytes=after["size"], full_sha256=after["artifact_id"],
                  delta_sha256=Path(request["path"]).name.split(".", 1)[0],
                  reused_fixed_blocks=sum(chunk["sha256"] in prior for chunk in after["chunks"]),
                  fixed_blocks=len(after["chunks"]), world_files=len(world_files(new, product)),
                  installed_executable_sha256=case["updated"]["executable_sha256"],
                  restored_executable_sha256=case["restored"]["executable_sha256"])
    if product == "sdk":
        bad = case["misbound"]
        check(bad["installed_state_unchanged"] and not bad["staged"] and "worlds" in bad["reason"]
              and bad["code"] == "EXECUTION_FAILED", "Signed world mismatch")
        output["signed_mismatch"] = bad
    if product == "player":
        progress = case["progress"]
        check(case["listing"]["worlds"] == new["worlds"] and case["listing"]["entry_world_id"] == "coast"
              and case["updated"] == case["reactivated"] and progress["initial"] != progress["continued"]
              and progress["before_tick"] == 1400 and progress["after_tick"] == progress["rollback_tick"] == 5207
              and set(progress["reopened"]) == set(new["worlds"]), "Player progress")
        saves = progress["reopened"]
        check(len({item["save_sha256"] for item in saves.values()}) == 3 and
              all(r["saved_tick"] == 12 and r["resumed_tick"] == 15 for r in saves.values()), "World slots")
        output["progress"] = progress
    return output


def summarize(args):
    base = args.m20_root.resolve()
    folder = base / "causeway-delta"
    old = read(base / "headland/packages/index.json", BEFORE)
    new = read(base / "causeway/packages/index.json", args.after_pin)
    kit = read(base / "delta-portable-5190ee4c/archives/manifest.json", KIT)
    script = HERE / "check_m20_causeway_delta.py"
    result = dict(scope="Windows and WSL2 local HTTP loopback, temporary TUF keys", external_distribution=False,
                  script_sha256=digest(script), source_index_sha256=BEFORE, target_index_sha256=args.after_pin,
                  source=old["release_id"], target=new["release_id"], worlds=new["worlds"], entry=new["entry_world_id"],
                  kit_manifest_sha256=KIT, evidence={}, platforms={}, commands=0, full_bytes=0, transfer_bytes=0,
                  reused_fixed_blocks=0, fixed_blocks=0, portable_verified=0, mismatch_checks=0)
    check(set(old["worlds"]) == {"coast"} and set(new["worlds"]) == {"coast", "gate", "lamp"}
          and old["entry_world_id"] == new["entry_world_id"] == "coast", "World change")
    for host in ("windows", "linux"):
        platform = host + "-x64"
        pair = {}
        for mode in ("transport", "portable"):
            path = folder / f"{args.batch}-{host}-{mode}.json"
            report = read(path)
            check(report["passed"] and report["platform"] == platform and report["before_pin"] == BEFORE and
                  report["after_pin"] == args.after_pin and report["script_sha256"] == result["script_sha256"]
                  and set(report["products"]) == PRODUCTS, path.name)
            for version, spec in zip((old, new), report["identities"], strict=True):
                check(spec["worlds"] == version["worlds"] and spec["id"] == version["release_id"], "World identity")
            result["evidence"][path.name] = digest(path)
            pair[mode] = report
        wire, binary = pair["transport"], pair["portable"]
        name = "b3d-update-" + platform + (".zip" if host == "windows" else ".tar.gz")
        check(kit["products"][name] == binary["bundle"], "Updater")
        fail = wire["fallback"]
        check(fail["bad_auth"] == dict(reason="PERMISSION_DENIED", published=False, target_requests=0)
              and not fail["both_damaged"]["published"] and fail["both_damaged"]["reason"] == "INTEGRITY_ERROR",
              "Refusal")
        group = dict(host=wire["host"], installer_sha256=binary["installer_sha256"], updater=binary["bundle"],
                     sdk_fallback={}, products={})
        for key in ("missing", "damaged", "invalid_recipe"):
            sample = fail[key]
            check(sample["byte_equal"] and sample["mode"] == "range" and
                  sample["target_sha256"] == wire["products"]["sdk"]["original"]["target_sha256"], key)
            group["sdk_fallback"][key] = dict(bytes=sample["target_bytes"], reason=sample["transfer"]["details"])
        for role in sorted(PRODUCTS):
            record = verify_case(old, new, platform, role, wire["products"][role], binary["products"][role])
            group["products"][role] = record
            result["portable_verified"] += 1
            for key in ("commands", "full_bytes", "transfer_bytes", "fixed_blocks", "reused_fixed_blocks"):
                result[key] += record[key]
            if "signed_mismatch" in record:
                # Separate SDK invocation against an isolated, deliberately inconsistent index.
                result["mismatch_checks"] += 1
        result["platforms"][platform] = group
    check(len({g["products"]["player"]["progress"]["gameplay_digest"] for g in result["platforms"].values()}) == 1,
          "Cross-platform coast outcome")
    check(result["mismatch_checks"] == 2 and result["portable_verified"] == 8, "Matrix")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--after-pin", required=True)
    parser.add_argument("--m20-root", type=Path, default=PROJECT / ".runtime/m20")
    parser.add_argument("--batch", default="causeway")
    parser.add_argument("--summary", type=Path, default=(PROJECT / "docs/game" if HERE.name == "scripts" else HERE)
                        / "M20_CAUSEWAY_DELTA.json")
    parser.add_argument("--write", action="store_true")
    params = parser.parse_args()
    if not re.fullmatch("[a-zA-Z0-9_-]{1,48}", params.batch):
        parser.error("Invalid batch")
    output = summarize(params)
    if params.write:
        params.summary.write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n",
                                  encoding="utf8", newline="\n")
    check(output == read(params.summary), "Summary mismatch")
    print(output["portable_verified"], output["commands"], output["full_bytes"], output["transfer_bytes"])
    print(f"Savings: {100*(1-output['transfer_bytes']/output['full_bytes']):.2f}%")
    for host, group in output["platforms"].items():
        for role, entry in group["products"].items():
            print(host, role, entry["full_bytes"], entry["transfer_bytes"], entry["world_files"])
