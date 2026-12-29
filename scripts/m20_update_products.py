"""驗收獨立更新器安裝與升級專服、SDK。僅使用隔離的本機 HTTPS 倉及新建目錄。"""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from check_m20_update import BASE, PLATFORM, PROJECT, SUFFIX, check, digest, repository, run
from m20_tuf_fixture import create_fixture


def verify_content(report, label, product, path, manifest_digest):
    manifest = path / "manifest.json"
    check(digest(manifest) == manifest_digest, label + " manifest")
    files = json.loads(manifest.read_bytes())["files"]
    for entry in files:
        file = (path / entry["path"]).resolve(strict=True)
        check(file.is_relative_to(path) and digest(file) == entry["sha256"], label + " " + entry["path"])
    exe = path / ("b3d-" + product + SUFFIX)
    schema_flag = "--schema" if product == "server" else "schema"
    code, schema = run(report, label + "-schema", [exe, schema_flag], cwd=path)
    check(code == 0 and schema["protocol"] == "1.0", label + " schema")
    if product == "server":
        check({"game.net.start", "game.net.step", "game.net.stop"} <= set(schema["operations"]),
              label + " operations")
    else:
        check(schema["ok"] and schema["platform"] == PLATFORM and schema["product"] == product
              and schema["provides"] == ["b3d.counter/1"]
              and {"build", "inspect", "run"} <= set(schema["commands"]), label + " SDK")
        names = {entry["path"] for entry in files}
        check({"include/abi.hpp", "include/host.hpp", "example/counter.cpp", "example/CMakeLists.txt"} <= names
              and any(name.startswith("lib/") for name in names), label + " SDK files")
    return len(files)


def exercise(home, updater, report):
    docs = PROJECT / "docs/game"
    preview = json.loads((docs / "M20_PREVIEW.json").read_bytes())
    evidence = json.loads((docs / "M20_UPDATE_RESULTS.json").read_bytes())
    pin = evidence["platforms"][PLATFORM.split("-")[0]]
    tool = BASE / "beacon" / "離線 測試" / PLATFORM / "player" / ("b3d-install" + SUFFIX)
    check(digest(updater) == pin["executable_sha256"] and digest(tool) == pin["installer_sha256"]
          and preview["release_id"] == evidence["release_id"], "unexpected updater or installer")
    fixture = create_fixture(parent=home)
    root = Path(fixture["root"])
    report.update(updater_sha256=digest(updater), installer_sha256=digest(tool), root_sha256=digest(root))
    products = ("server", "sdk")
    expected = {product: {} for product in products}
    previous = None
    with repository(fixture, report, True) as server:
        for stage in ("harbor", "beacon"):
            server.active = stage
            index = BASE / stage / "packages/index.json"
            release = json.loads(index.read_bytes())
            rid = release["release_id"]
            if stage == "beacon":
                check(rid == preview["release_id"] and digest(index) == preview["evidence_sha256"]["packages/index.json"],
                      "unexpected preview release")
            for product in products:
                row, = [p for p in release["packages"] if p["product"] == product and p["platform"] == PLATFORM]
                label = product + "-" + stage
                target = home / product
                state = target / ".b3d-install/state.json"
                expected[product][rid] = (digest(index), row["manifest_digest"])
                args = [updater, "update", "--repository", report["repository"], "--root", root,
                        "--root-sha256", report["root_sha256"], "--installer", tool,
                        "--installer-sha256", report["installer_sha256"], "--cache", home / "cache",
                        "--product", product, "--target", target, "--expected-release-id", previous or "none",
                        "--release-id", rid, "--idempotency-key", label]
                code, response = run(report, label, args, ca=server.ca)
                check(code == 0 and response["success"], label + " update")
                result = response["result"]
                item, = result["items"]
                check(result["index_sha256"] == digest(index) and result["product"] == product
                      and result["transfer"]["artifact_id"] == row["artifact_id"]
                      and result["transfer"]["downloaded_bytes"] == row["size"]
                      and item["ok"] and item["current"] == rid and not item.get("replayed"), label + " product")
                before = digest(state)
                start = len(report["http"])
                code, replay = run(report, label + "-replay", args, ca=server.ca)
                check(code == 0 and replay["success"], label + " replay")
                second, = replay["result"]["items"]
                check(second["ok"] and second["replayed"] and second["receipt"] == item["receipt"]
                      and replay["result"]["transfer"]["downloaded_bytes"] == 0
                      and not any(r["range"] for r in report["http"][start:])
                      and digest(state) == before, label + " duplicate commit")
                request = dict(protocol="1.0", request_id=label, operation="game.install.inspect",
                               targets=[str(target)], parameters={})
                code, inspection = run(report, label + "-inspect", [tool, "--json"], stdin=request)
                check(code == 0 and inspection["success"], label + " inspect")
                installed, = inspection["result"]["items"]
                versions = installed["versions"]
                check(installed["current"] == rid and set(versions) == set(expected[product]), label + " versions")
                for key, version in versions.items():
                    check(version["verified"] and version["product"] == product and version["platform"] == PLATFORM
                          and (version["trusted_index_sha256"], version["manifest_digest"]) == expected[product][key],
                          label + " inventory")
                path = Path(versions[rid]["path"]).resolve(strict=True)
                check(path.is_relative_to(target), label + " version path")
                count = verify_content(report, label, product, path, row["manifest_digest"])
                report["results"][label] = dict(current=rid, previous=previous, files=count,
                                                 state_sha256=before, downloaded_bytes=row["size"],
                                                 replay_downloaded_bytes=0, receipt_reused=True)
            previous = rid
    check(report["http"] and all(r["tls"] for r in report["http"]), "HTTPS required")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--updater", required=True, type=Path, help="已完整解壓的獨立更新器執行檔")
    parser.add_argument("--report", required=True, type=Path, help="尚不存在的驗收紀錄")
    args = parser.parse_args()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    report = dict(passed=False, platform=PLATFORM, commands=[], http=[], results={})
    with args.report.open("x", encoding="utf8") as output:
        try:
            with TemporaryDirectory(prefix="b3d-products-") as tmp:
                exercise(Path(tmp).resolve(), args.updater.resolve(strict=True), report)
            report["passed"] = True
        except Exception as error:
            report["failure"] = repr(error)
            raise
        finally:
            json.dump(report, output, ensure_ascii=False, indent=2)
    print(json.dumps(dict(platform=PLATFORM, commands=len(report["commands"]), requests=len(report["http"]),
                          results=report["results"], report_sha256=digest(args.report))))


if __name__ == "__main__":
    main()
