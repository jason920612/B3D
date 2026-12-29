"""M20-A08 共用塊重組、回退移除及離線存讀。只使用本機已核對的兩版測試候選。"""
import argparse
import json
import os
from pathlib import Path
import platform
import tarfile
import tempfile
import zipfile

from check_m20_update import BASE, PLATFORM, PROJECT, SUFFIX, check, create_fixture, digest, repository, run


PRODUCTS = ("player", "editor")


def exercise(home, report):
    extension = ".zip" if os.name == "nt" else ".tar.gz"
    archive = PROJECT/"dist/B3D-M20-updater-17b4d51a"/("b3d-update-" + PLATFORM + extension)
    report["archive_sha256"] = digest(archive)
    verified = json.loads((PROJECT/"docs/game/M20_UPDATE_RESULTS.json").read_bytes())
    trusted = verified["platforms"][PLATFORM.split("-")[0]]
    check(report["archive_sha256"] == trusted["sha256"], "Unrecognized test updater archive")
    if os.name == "nt":
        with zipfile.ZipFile(archive) as package:
            package.extractall(home)
    else:
        with tarfile.open(archive) as package:
            package.extractall(home, filter="data")
    updater = home/"b3d-update"/("b3d-update" + SUFFIX)
    installer = BASE/"beacon/離線 測試"/PLATFORM/"player"/("b3d-install" + SUFFIX)
    preview = json.loads((PROJECT/"docs/game/M20_PREVIEW.json").read_bytes())
    previous = preview["recovery"][PLATFORM.split("-")[0]]
    report.update(updater_sha256=digest(updater), installer_sha256=digest(installer))
    check(report["updater_sha256"] == trusted["executable_sha256"], "Unexpected updater")
    check(report["installer_sha256"] == previous["installer_sha256"], "Unexpected installer")
    old, new = previous["upgraded_from"], preview["release_id"]
    pins = {old: "91d0c72e940cf50c739692a395f331d0efc75ccbdfa43115b4f70c9135977512",
            new: preview["evidence_sha256"]["packages/index.json"]}
    rows = {}
    for name, release in (("harbor", old), ("beacon", new)):
        index = BASE/name/"packages/index.json"
        check(digest(index) == pins[release], name + " index mismatch")
        data = json.loads(index.read_bytes())
        check(data["release_id"] == release, name + " release mismatch")
        rows[release] = {r["product"]: r for r in data["packages"]
                         if r["platform"] == PLATFORM and r["product"] in PRODUCTS}
    report.update(releases=rows, index_sha256=pins)
    fixture = create_fixture(parent=home)
    root, cache = Path(fixture["root"]), home/"cache"
    targets = {f"{product}-{letter}": home/f"{product}-{letter}" for product in PRODUCTS for letter in "AB"}

    def install(server, product, letter, release, expected):
        target = f"{product}-{letter}"
        label = f"{target}-{server.active}"
        row = rows[release][product]
        start = len(server.requests)
        code, result = run(report, label, [
            updater, "update", "--repository", report["repository"], "--root", root,
            "--root-sha256", digest(root), "--cache", cache, "--product", product,
            "--installer", installer, "--installer-sha256", report["installer_sha256"],
            "--expected-release-id", expected, "--release-id", release, "--idempotency-key", label,
            "--target", targets[target]], ca=server.ca, cwd=home)
        check(code == 0 and result["success"], label)
        body = result["result"]
        item, = body["items"]
        transfer = body["transfer"]
        check(item["current"] == release and item["ok"] and body["index_sha256"] == pins[release]
              and transfer["artifact_id"] == row["artifact_id"], label + " package")
        requests = server.requests[start:]
        check(any(r["path"] == "/metadata/timestamp.json" and r["status"] == 200 for r in requests),
              label + " expected metadata refresh")
        if letter == "B":
            check(transfer["mode"] == "cache" and transfer["reused_bytes"] == row["size"]
                  and transfer["reused_chunks"] == len(row["chunks"]) and transfer["downloaded_bytes"] == 0
                  and transfer["requests"] == 0 and not any(r["path"].endswith(row["filename"]) for r in requests),
                  label + " did not rebuild entirely from blocks")
            report["reuse"][product] = transfer
        check(digest(cache/"archives"/row["artifact_id"]) == row["artifact_id"], label + " archive")

    def native(label, operation, keys, **params):
        request = dict(protocol="1.0", operation="game.install." + operation, request_id=label,
                       parameters=params, targets=[str(targets[k]) for k in keys], options=dict(idempotency_key=label))
        code, data = run(report, label, [installer, "--json"], stdin=request, cwd=home)
        check(code == 0 and data["success"], label)
        items = data["result"]["items"]
        check(len(items) == len(keys) and all(Path(i["target"]) == targets[k] for k, i in zip(keys, items)), label)
        return dict(zip(keys, items))

    def inventory(label):
        items = native(label, "inspect", targets)
        refs = {}
        for key, item in items.items():
            product, letter = key.split("-")
            active = new if letter == "B" or label == "before" else old
            versions = {new} if letter == "B" else ({old} if label == "after" else {old, new})
            check(item["current"] == active and set(item["versions"]) == versions and not item["retained"], key)
            for rid, value in item["versions"].items():
                row = rows[rid][product]
                path = Path(value["path"]).resolve(strict=True)
                check(value["verified"] and path.is_relative_to(targets[key])
                      and value["manifest_digest"] == row["manifest_digest"]
                      and value["trusted_index_sha256"] == pins[rid], key + " inventory")
                for chunk in row["chunks"]:
                    sha = chunk["sha256"]
                    block = cache/"chunks"/sha
                    check(block.stat().st_size == chunk["size"] and digest(block) == sha, key + " cache block")
                    refs.setdefault(sha, []).append(dict(target=key, release_id=rid, offset=chunk["offset"]))
        check(set(refs) == {p.name for p in (cache/"chunks").iterdir()}, "Unaccounted blocks")
        report["references"][label] = refs
        return items

    with repository(fixture, report, True) as server:
        server.active = "harbor"
        for product in PRODUCTS:
            install(server, product, "A", old, "none")
        server.active = "beacon"
        for product in PRODUCTS:
            install(server, product, "A", new, old)
            # 只在測試暫存內移走組裝包與解壓目錄，排除已有完整包可直接重用的情形。
            for name in ("archives", "staged"):
                (cache/name/rows[new][product]["artifact_id"]).rename(home/f"{product}-{name}")
            install(server, product, "B", new, "none")

    check(report["repository_stopped"], "Test repository still running")
    before = inventory("before")
    unchanged = {k: digest(t/".b3d-install/state.json") for k, t in targets.items() if k.endswith("-B")}
    save = home/"checkpoint.json"
    player = Path(before["player-B"]["versions"][new]["path"])/("b3d-player" + SUFFIX)
    code, partial = run(report, "checkpoint", [player, "--headless", "--ticks", 300, "--save", save], cwd=home)
    check(code == 1 and partial["saved"] and partial["tick"] == 300 and partial["policy"]["reason"] == "tick_budget",
          "Failed to save checkpoint")
    report["save_sha256"] = digest(save)
    a_keys = [k for k in targets if k.endswith("-A")]
    native("rollback", "rollback", a_keys, expected_release_id=new, release_id=old)
    inventory("rollback")
    check(report["references"]["before"] == report["references"]["rollback"], "Rollback dropped a reference")
    native("remove", "remove", a_keys, expected_release_id=old, release_id=new)
    after = inventory("after")
    for key in a_keys:
        check(not Path(before[key]["versions"][new]["path"]).exists(), key + " not physically removed")
    for sha, refs in report["references"]["before"].items():
        kept = [r for r in refs if r["release_id"] != new or r["target"] not in a_keys]
        check(kept and report["references"]["after"][sha] == kept, "Unexpected remaining references")
    for key in unchanged:
        check(after[key]["versions"][new]["path"] == before[key]["versions"][new]["path"], key + " moved")
    code, game = run(report, "offline-player", [player, "--headless", "--load", save], cwd=home)
    check(code == 0 and game["loaded"] and game["policy"]["status"] == "completed"
          and game["observation"]["returned"] and game["digest"] == preview["mission_digest"], "Offline player")
    editor = Path(after["editor-B"]["versions"][new]["path"])/("b3d-editor" + SUFFIX)
    code, schema = run(report, "offline-editor", [editor, "schema", "game.editor.open"], cwd=home)
    check(code == 0 and schema["items"][0]["operation"] == "game.editor.open", "Offline editor")
    check(digest(save) == report["save_sha256"], "Changed checkpoint")
    for key in unchanged:
        check(digest(targets[key]/".b3d-install/state.json") == unchanged[key], key + " installation changed")
    report.update(state_sha256=unchanged, tick=game["tick"], mission_digest=game["digest"],
                  editor_schema_digest=schema["digest"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    report = dict(passed=False, platform=PLATFORM, host=platform.platform(), commands=[], http=[], references={}, reuse={})
    with args.report.open("x", encoding="utf8") as output:
        try:
            with tempfile.TemporaryDirectory(prefix="b3d-share-") as temp:
                exercise(Path(temp).resolve(), report)
            report["passed"] = True
        except Exception as error:
            report["failure"] = repr(error)
            raise
        finally:
            json.dump(report, output, ensure_ascii=False, indent=2)
    print(json.dumps(dict(passed=True, platform=PLATFORM, commands=len(report["commands"]), tick=report["tick"],
                          reused_bytes={p: r["reused_bytes"] for p, r in report["reuse"].items()})))


if __name__ == "__main__":
    main()
