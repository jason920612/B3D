"""量測實際預覽包在本機 HTTPS 空快取安裝和已驗證塊重組的成本。"""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import tarfile
import tempfile
import threading
import time
import zipfile

from check_m20_update import (
    BASE, PLATFORM, PROJECT, SUFFIX, check, create_fixture, digest, repository, run,
)


def read(path):
    return json.loads(path.read_bytes())


def apparent_bytes(folder):
    """加總一般檔案的邏輯長度。更新中暫存檔有可能在掃描時被搬走。"""
    size = 0
    try:
        # Close the directory cursor before descending. On Windows a cursor can
        # hold a directory open and prevent the updater's atomic rename.
        with os.scandir(folder) as cursor:
            entries = list(cursor)
        for item in entries:
            try:
                if item.is_dir(follow_symlinks=False):
                    if not (SUFFIX and item.name.startswith(".b3d-stage-")):
                        size += apparent_bytes(item.path)
                elif item.is_file(follow_symlinks=False):
                    size += item.stat(follow_symlinks=False).st_size
            except FileNotFoundError:
                continue
    except FileNotFoundError:
        pass
    return size


def packaged_tools(home, preview):
    evidence = read(PROJECT / "docs/game/M20_UPDATE_RESULTS.json")
    check(evidence["release_id"] == preview["release_id"], "updater evidence")
    info = evidence["platforms"][PLATFORM.split("-")[0]]
    archive = PROJECT / "dist" / ("B3D-M20-updater-" + preview["release_id"][:8]) / info["archive"]
    check(digest(archive) == info["sha256"], "updater archive")
    if SUFFIX:
        with zipfile.ZipFile(archive) as package:
            package.extractall(home)
    else:
        with tarfile.open(archive) as package:
            package.extractall(home, filter="data")
    updater = home / "b3d-update" / ("b3d-update" + SUFFIX)
    installer = home / ("b3d-install" + SUFFIX)
    shutil.copyfile(BASE / "beacon/離線 測試" / PLATFORM / "player" / installer.name, installer)
    installer.chmod(0o700)
    check(digest(updater) == info["executable_sha256"] and digest(installer) == info["installer_sha256"],
          "trusted executables")
    return updater, installer, info


def measure(report, folder, command, server, package, reused):
    cache, target = folder / "cache", folder / "installed"
    samples = []
    stop = threading.Event()
    start = time.perf_counter()

    def sample():
        cached, installed = apparent_bytes(cache), apparent_bytes(target)
        samples.append([round((time.perf_counter() - start) * 1000, 3), cached, installed])

    def observe():
        try:
            while not stop.wait(.005):
                sample()
        except OSError as error:
            report["sampling_error"] = str(error)

    first = len(report["http"])
    sample()
    worker = threading.Thread(target=observe)
    worker.start()
    try:
        code, reply = run(report, folder.name, [*command, "--target", target, "--cache", cache],
                          cwd=folder, ca=server.ca)
    finally:
        stop.set()
        worker.join()
    sample()
    check("sampling_error" not in report and code == 0 and reply["success"], str(reply)[:500])
    report["commands"][-1]["samples_ms_cache_target_bytes"] = samples
    update_ms = report["commands"][-1]["elapsed_ms"]
    result = reply["result"]
    transfer = result["transfer"]
    requests = report["http"][first:]
    ranges = [r for r in requests if r["path"].endswith(package["filename"])]
    check(all(r.get("tls") and r["status"] == 206 for r in ranges), "HTTPS Range")
    check(transfer["artifact_id"] == package["artifact_id"] and
          transfer["reused_bytes"] == samples[0][1] == reused and
          transfer["downloaded_bytes"] == sum(r["size"] for r in ranges) == package["size"] - reused and
          len(ranges) == transfer["requests"], "transferred bytes")
    item, = result["items"]
    check(item["ok"] and item["current"] == report["release_id"], "installation")
    active = Path(item["path"]).resolve()
    check(active.is_relative_to(target) and digest(active / "manifest.json") == package["manifest_digest"],
          "installed manifest")
    check(digest(cache / "archives" / package["artifact_id"]) == package["artifact_id"], "rebuilt archive")
    data = dict(update_ms=update_ms, fetch_ms=transfer["elapsed_ms"],
                reused_bytes=reused, downloaded_bytes=transfer["downloaded_bytes"],
                package_requests=len(ranges), samples=len(samples),
                cache_final_bytes=samples[-1][1], install_final_bytes=samples[-1][2],
                install_max_observed_bytes=max(s[2] for s in samples),
                combined_max_observed_bytes=max(s[1]+s[2] for s in samples))
    if not reused:
        product = package["product"]
        flag = "--capabilities" if product == "player" else "capabilities"
        for label in ("first", "second"):
            exe = active / ("b3d-" + product + SUFFIX)
            code, cap = run(report, product + "-" + label, [exe, flag], cwd=active)
            check(code == 0 and ("--headless" in cap.get("flags", []) if product == "player"
                                 else "project" in cap.get("panels", [])), "CLI capabilities")
            data[label + "_capabilities_ms"] = report["commands"][-1]["elapsed_ms"]
    return data


def experiment(home, report):
    preview = read(PROJECT / "docs/game/M20_PREVIEW.json")
    index = read(BASE / "beacon/packages/index.json")
    old = read(BASE / "harbor/packages/index.json")
    check(index["release_id"] == preview["release_id"], "preview")
    updater, installer, info = packaged_tools(home, preview)
    report.update(release_id=index["release_id"], previous_release_id=old["release_id"],
                  updater_archive_sha256=info["sha256"], installer_sha256=info["installer_sha256"])
    fixture = create_fixture(parent=home)
    root = Path(fixture["root"])
    with repository(fixture, report, True) as server:
        server.active = "beacon"
        for product in ("player", "editor"):
            def row(source):
                selected, = [p for p in source["packages"] if p["platform"] == PLATFORM and p["product"] == product]
                return selected
            package, previous = row(index), row(old)
            check(preview["artifacts"][package["filename"]] == package["artifact_id"], "preview artifact")
            old_hashes = {c["sha256"] for c in previous["chunks"]}
            chunks = package["chunks"]
            reusable = sum(c["size"] for c in chunks if c["sha256"] in old_hashes)
            results = dict(archive_sha256=package["artifact_id"], archive_bytes=package["size"],
                           chunks=len(chunks), previous_reusable_bytes=reusable,
                           previous_missing_bytes=package["size"] - reusable)
            report["products"][product] = results
            cases = [("full", 0), ("chunks_only", len(chunks))]
            if len(chunks) > 1:
                cases.append(("missing_last", len(chunks) - 1))
            for name, count in cases:
                folder = home / (product + "-" + name)
                folder.mkdir()
                if count:
                    destination = folder / "cache/chunks"
                    destination.mkdir(parents=True)
                    for chunk in chunks[:count]:
                        source = home / (product + "-full") / "cache/chunks" / chunk["sha256"]
                        check(digest(source) == chunk["sha256"], "initial chunk")
                        shutil.copyfile(source, destination / source.name)
                cmd = [updater, "update", "--repository", report["repository"], "--root", root,
                       "--root-sha256", digest(root), "--product", product, "--installer", installer,
                       "--installer-sha256", info["installer_sha256"], "--expected-release-id", "none",
                       "--release-id", index["release_id"], "--idempotency-key", folder.name]
                results[name] = measure(report, folder, cmd, server, package, sum(c["size"] for c in chunks[:count]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    report = dict(platform=PLATFORM, host=platform.platform(), commands=[], http=[], products={},
                  passed=False, scope="one loopback HTTPS sample per case; filesystem cache not flushed")
    with args.report.open("x", encoding="utf8") as out:
        try:
            with tempfile.TemporaryDirectory(prefix="b3d-cost-") as tmp:
                experiment(Path(tmp).resolve(), report)
            report["passed"] = True
        finally:
            json.dump(report, out, indent=2)
    print(json.dumps(report["products"], indent=2))


if __name__ == "__main__":
    main()
