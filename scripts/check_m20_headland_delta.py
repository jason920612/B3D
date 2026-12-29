"""Seawall → Headland. Read-only inputs, isolated temporary roots and fresh reports."""
import argparse
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

BASE = Path(__file__).resolve().parents[1] / ".runtime/m20"
from check_m20_delta import run as transport
from check_m20_delta_portable import PLATFORM, SUFFIX, check, digest, player, installed_files, repository, run, unpack
from b3d import m20_archive


SEAWALL = "d702db2bdd1f473465dfa40c87e0f652d4307464e62eaf9384811cba8fca5923"
KIT_PIN = "e34c801ac91036e20a48557edfafecddc6e8e381c285e042ba76075cafe3ee87"


def package(folder, pin, product):
    index = folder / "index.json"
    check(digest(index) == pin, "pinned index")
    info = json.loads(index.read_bytes())
    row, = [r for r in info["packages"] if r["product"] == product and r["platform"] == PLATFORM]
    check(row["filename"] == f"b3d-{product}-{PLATFORM}" + (".zip" if SUFFIX else ".tar.gz"),
          "product name")
    check(digest(folder / row["filename"]) == row["artifact_id"], "artifact")
    return dict(folder=folder, row=row, release=info["release_id"], index=pin)


def exercise(work, old, new, exe, installer, installer_sha256, repo):
    product = old["row"]["product"]
    log = dict(product=product, before=old["release"], after=new["release"], commands=[])
    cache, target = work / "cache", work / "單獨 安裝"

    def command(label, argv, request=None, success=True):
        detail = {"commands": []}
        code, response = run(detail, label, argv, stdin=request, cwd=work)
        log["commands"].append(dict(label=label, exit_code=code, elapsed_ms=detail["commands"][0]["elapsed_ms"]))
        check((code == 0) == success, (product, label, code, response.get("error")))
        return response

    def update(label, version):
        row = version["row"]
        cmd = [exe, "update", "--repository", repo[label], "--root", repo["root"],
               "--root-sha256", digest(repo["root"]), "--cache", cache, "--product", product,
               "--installer", installer, "--installer-sha256", installer_sha256, "--target", target,
               "--expected-release-id", "none" if label == "prior" else old["release"],
               "--release-id", version["release"], "--idempotency-key", product + "-" + label]
        if label != "prior":
            cmd += ["--delta-base-sha256", old["row"]["artifact_id"]]
        first = len(repo["requests"])
        response = command(label, cmd, success=label != "invalid")
        requests = repo["requests"][first:]
        check(requests and all(r["repo"] == label for r in requests), "repo")
        if label == "invalid":
            check(response["error"]["code"] == "PERMISSION_DENIED" and
                  all(r["path"].startswith("/metadata/") for r in requests), "trust")
            log["rejected"] = dict(code="PERMISSION_DENIED", target_requests=0)
            return
        result = response["result"]
        check(response["success"] and result["index_sha256"] == version["index"]
              and result["trust"]["target_sha256"] == row["artifact_id"]
              and result["trust"]["target_length"] == row["size"]
              and result["release_id"] == version["release"] and result["installer_sha256"] == installer_sha256,
              "authorization")
        archive = cache / "archives" / row["artifact_id"]
        check(archive.read_bytes() == (version["folder"] / row["filename"]).read_bytes(), "archive")
        m20_archive.verify(archive, row)
        t = result["transfer"]
        files = [r for r in requests if r["path"].startswith("/targets/") and not r["path"].endswith(".index.json")]
        check(t["downloaded_bytes"] == sum(r["size"] for r in files) and t["requests"] == len(files) and
              t["request_log"] == [dict(range=r["range"], status=r["status"]) for r in files], "transfer")
        if label == "current":
            check(t["mode"] == "delta" and t["delta"]["details"] == "verified" and len(files) == 1 and
                  ".b3d-delta-" in files[0]["path"] and t["downloaded_bytes"] < row["size"], t)
        log[label] = dict(mode=t["mode"], expected_sha256=row["artifact_id"], byte_equal=True,
                          requests=files, transferred=t["downloaded_bytes"], full_bytes=row["size"])

    def inspect(label, version):
        check(digest(installer) == installer_sha256, "installer digest")
        query = dict(protocol="1.0", request_id=label, operation="game.install.inspect",
                     targets=[str(target)], parameters={})
        item, = command(label, [installer, "--json"], query)["result"]["items"]
        check(item["current"] == version["release"] and item["recovery"] == "clean", label)
        for selected in ([old] if label == "baseline" else [old, new]):
            info = item["versions"][selected["release"]]
            check(info["verified"] and info["trusted_index_sha256"] == selected["index"]
                  and info["manifest_digest"] == selected["row"]["manifest_digest"], "installed version")
        folder = Path(item["path"])
        manifest = folder / "manifest.json"
        check(digest(manifest) == version["row"]["manifest_digest"], "installed manifest")
        entry = "b3d-" + product + SUFFIX
        pin, = [f["sha256"] for f in json.loads(manifest.read_bytes())["files"] if f["path"] == entry]
        check(digest(folder / entry) == pin, "installed executable")
        log[label] = dict(release_id=item["current"], executable_sha256=pin, recovery=item["recovery"])
        return folder

    update("prior", old)
    initial = inspect("baseline", old)
    state = target / ".b3d-install/state.json"
    before = digest(state)
    update("invalid", new)
    check(digest(state) == before and not (cache / "archives" / new["row"]["artifact_id"]).exists(),
          "rejected update published")
    update("current", new)
    inspect("updated", new)
    request = dict(protocol="1.0", request_id="rollback", operation="game.install.rollback",
                   targets=[str(target)], options=dict(idempotency_key=product+"-rollback"),
                   parameters=dict(expected_release_id=new["release"], release_id=old["release"]))
    command("rollback", [installer, "--json"], request)
    check(inspect("restored", old) == initial and log["restored"] == log["baseline"], "rollback")
    check(digest(cache / "archives" / old["row"]["artifact_id"]) == old["row"]["artifact_id"], "old archive")
    return log


def portable(args):
    kit = args.m20_root / "delta-portable-5190ee4c/archives"
    check(digest(kit / "manifest.json") == KIT_PIN, "kit manifest")
    base = player(args.before, SEAWALL)
    folder = args.before.parent / "離線 測試" / PLATFORM / "player"
    installer = folder / ("b3d-install" + SUFFIX)
    pin = installed_files(folder, base["row"])[installer.name]
    with TemporaryDirectory(prefix="b3d-hd-") as tmp:
        home = Path(tmp).resolve()
        exe, meta = unpack(kit, home)
        result = dict(platform=PLATFORM, bundle=meta, installer_sha256=pin, products={})
        with repository(home, args.before, args.after, platform=PLATFORM) as repo:
            for product in ("sdk", "server", "editor"):
                area = home / product
                area.mkdir()
                old = package(args.before, SEAWALL, product)
                new = package(args.after, args.after_pin, product)
                report = exercise(area, old, new, exe, installer, pin, repo)
                result["products"][product] = report
                print(PLATFORM, product, report["current"]["transferred"], "rollback OK", flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("transport", "portable"))
    parser.add_argument("--after-pin", required=True)
    parser.add_argument("--m20-root", type=Path, default=BASE, help="M20 產物根目錄")
    parser.add_argument("--batch", required=True, help="新批次名，報告按平台及模式命名")
    args = parser.parse_args()
    if not re.fullmatch("[a-zA-Z0-9_-]{1,48}", args.batch):
        parser.error("批次名只能含英數字、連字號或底線，至多 48 字元")
    args.m20_root = args.m20_root.resolve()
    args.before, args.after = args.m20_root / "seawall/packages", args.m20_root / "headland/packages"
    args.before_pin = SEAWALL
    check(digest(args.before/"index.json") == SEAWALL and digest(args.after/"index.json") == args.after_pin,
          "indices")
    folder = args.m20_root / "headland-delta"
    folder.mkdir(exist_ok=True)
    args.report = folder / f"{args.batch}-{PLATFORM.split('-')[0]}-{args.mode}.json"
    check(not args.report.exists(), "請使用新的批次名稱")
    result = transport(args) if args.mode == "transport" else portable(args)
    result.update(passed=True, before_pin=SEAWALL, after_pin=args.after_pin, script_sha256=digest(Path(__file__)))
    with args.report.open("x", encoding="utf8", newline="\n") as f:
        json.dump(result, f, indent=2)
    print(args.report.name, "OK")


if __name__ == "__main__":
    main()
