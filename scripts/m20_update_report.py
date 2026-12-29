"""核對解壓後的更新器實測及續傳紀錄，輸出本機預覽驗收摘要。"""
import argparse
import hashlib
import json
from pathlib import Path
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs/game"
RUN = ROOT / ".runtime/m20"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require(condition, label):
    if not condition:
        raise ValueError(label)


def verify_archive(path, metadata, expected):
    require(path.stat().st_size == metadata["size"] and digest(path) == metadata["sha256"], path.name)
    entry = "b3d-update/b3d-update"
    requirements = "b3d-update/requirements-m20-updater.txt"
    build = "b3d-update/build.json"
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as archive:
            count = len(archive.infolist())
            data = archive.read(entry + ".exe")
            lock = archive.read(requirements)
            report = json.loads(archive.read(build))
    else:
        with tarfile.open(path) as archive:
            count = len(archive.getmembers())
            require(archive.getmember(entry).mode == 0o755, "Linux executable mode")
            data = archive.extractfile(entry).read()
            lock = archive.extractfile(requirements).read()
            report = json.loads(archive.extractfile(build).read())
    require(report["passed"] and report["executable_sha256"] == expected and
            hashlib.sha256(lock).hexdigest() == report["requirements_sha256"], "build manifest")
    require(count == metadata["files"] and
            hashlib.sha256(data).hexdigest() == metadata["executable_sha256"] == expected, entry)


def platform_result(system, source, package, metadata, preview):
    report = json.loads(source.read_bytes())
    platform = system + "-x64"
    require(report["passed"] and report["platform"] == platform, source.name)
    verify_archive(package, metadata, report["updater_sha256"])
    installer = preview["recovery"][system]["installer_sha256"]
    require(report["installer_sha256"] == installer, "installer")
    commands = {row["case"]: row for row in report["commands"]}
    require(len(commands) == len(report["commands"]), "duplicate case")

    def response(case, code=0):
        row = commands[case]
        require(row["returncode"] == code, case)
        return row["response"]

    alert = "TLSV1_ALERT_UNKNOWN_CA"
    require(alert in report["tls"]["alerts"] and
            response("untrusted-https", 7)["error"]["code"] == "EXECUTION_FAILED", "TLS refusal")
    http = report["http"]
    require(http and all(row["tls"] == "TLSv1.3" for row in http) and
            any(row["status"] == 206 for row in http), "HTTPS transfer")
    for stage in ("graphics", "harbor", "beacon"):
        result = response(stage)["result"]
        release = report["releases"][stage]
        require(result["platform"] == platform and result["installer_sha256"] == installer and
                result["release_id"] == release["release_id"] and
                result["index_sha256"] == release["index_sha256"] and
                result["transfer"]["artifact_id"] == release["artifact_id"] and
                len(result["items"]) == 2 and all(item["ok"] and item["current"] == result["release_id"]
                                                  for item in result["items"]), stage)
    player = package.name.replace("b3d-update-", "b3d-player-")
    player_path = package.parent.with_name(package.parent.name.replace("-updater-", "-preview-")) / player
    require(release["release_id"] == preview["release_id"] and
            release["index_sha256"] == preview["evidence_sha256"]["packages/index.json"] and
            release["artifact_id"] == preview["artifacts"][player] == digest(player_path), "preview")
    if system == "windows":
        with zipfile.ZipFile(player_path) as archive:
            binary = archive.read("b3d-install.exe")
    else:
        with tarfile.open(player_path) as archive:
            binary = archive.extractfile("b3d-install").read()
    require(hashlib.sha256(binary).hexdigest() == installer, "packaged installer")
    replay = response("replay")["result"]
    require(replay["transfer"]["downloaded_bytes"] == 0 and len(replay["items"]) == 2 and
            all(item["replayed"] for item in replay["items"]), "replay")
    receipts = []
    for attempt in range(2):
        error = response(f"partial-{attempt}", 8)["error"]
        conflict, installed = error["details"]["items"]
        require(error["code"] == "PARTIAL" and not conflict["ok"] and
                conflict["error"]["code"] == "REVISION_CONFLICT" and installed["ok"] and
                installed.get("replayed", False) == bool(attempt), "partial")
        receipts.append(installed["receipt"])
    require(receipts[0] == receipts[1], "partial receipt")
    refusals = {"unsigned": "UnsignedMetadataError", "invalid": "UnsignedMetadataError",
                "expired": "ExpiredMetadataError", "downgrade": "BadVersionNumberError"}
    states = report["state_sha256"]
    for case, reason in refusals.items():
        error = response(case, 4)["error"]
        require(error["code"] == "PERMISSION_DENIED" and error["details"]["reason"] == reason
                and states[case] == states["beacon"], case)
    offline = report["offline"]
    require(report["repository_stopped"] and len(offline) == 2 and
            len({row["target"] for row in offline}) == 2, "offline targets")
    for index, row in enumerate(offline):
        game = response(f"offline-{index}")
        require(game["policy"]["status"] == "completed" and row["current"] == preview["release_id"]
                and game["tick"] == row["tick"] == 5207 and
                game["digest"] == row["digest"] == preview["mission_digest"], "offline completion")
    return {"archive": package.name, **metadata, "installer_sha256": installer,
            "report": source.name, "report_sha256": digest(source), "commands": len(commands),
            "tls_alert": alert, "tls13_requests": len(http), "replay_downloaded_bytes": 0,
            "partial_receipt_reused": True, "refused_without_state_change": refusals,
            "offline_completion_ticks": [row["tick"] for row in offline]}


def resume_result(source, updater, preview):
    report = json.loads(source.read_bytes())
    require(report["passed"] and report["release_id"] == preview["release_id"] and
            report["updater_sha256"] == updater["executable_sha256"], "resume identity")
    budget, interrupted, retry, replay = report["requests"]
    transfer = report["transfer"]
    require(budget["error"]["code"] == "RESOURCE_EXHAUSTED" and
            interrupted["error"]["code"] == "EXECUTION_FAILED" and retry["success"] and
            retry["result"]["transfer"] == transfer and replay["success"] and
            replay["result"]["items"][0]["replayed"] and
            replay["result"]["transfer"]["downloaded_bytes"] == 0, "resume sequence")
    size, block = transfer["size"], 4 * 1024 * 1024
    ranges = [[i, min(i + block, size) - 1] for i in range(0, size, block)]
    require(transfer["artifact_id"] == preview["artifacts"]["b3d-editor-windows-x64.zip"] and
            len(ranges) == 5 and report["ranges"] == ranges[:2] + ranges[1:] and
            transfer["request_log"] == [{"range": f"bytes={a}-{b}", "status": 206}
                                        for a, b in ranges[1:]] and
            transfer["reused_bytes"] == block and transfer["downloaded_bytes"] == size - block and
            transfer["downloaded_chunks"] == transfer["requests"] == 4 and
            transfer["reused_chunks"] == 1, "resume ranges")
    return {"report": source.name, "report_sha256": digest(source),
            **{k: transfer[k] for k in ("artifact_id", "size", "reused_bytes", "downloaded_bytes",
                                         "reused_chunks", "downloaded_chunks")}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="核對全部通過後重寫驗收摘要")
    args = parser.parse_args()
    preview = json.loads((DOCS / "M20_PREVIEW.json").read_bytes())
    folder = ROOT / "dist" / ("B3D-M20-updater-" + preview["release_id"][:8])
    manifest = json.loads((folder / "manifest.json").read_bytes())
    require(manifest["external_distribution"] is preview["external_distribution"] is False, "scope")
    results = {}
    for system, filename, ext in (("windows", "locked-zip-windows.json", "zip"),
                                  ("linux", "locked-tar-linux.json", "tar.gz")):
        package = folder / f"b3d-update-{system}-x64.{ext}"
        results[system] = platform_result(system, RUN / "update-check" / filename, package,
                                          manifest["products"][package.name], preview)
    summary = {"scope": "local HTTPS loopback on Windows and WSL, no public release",
               "release_id": preview["release_id"], "mission_digest": preview["mission_digest"],
               "platforms": results, "windows_editor_resume": resume_result(
                   RUN / "resume-update-final.json", results["windows"], preview)}
    path = DOCS / "M20_UPDATE_RESULTS.json"
    if args.write:
        path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n")
    require(json.loads(path.read_bytes()) == summary, "summary mismatch")
    print(path.name, digest(path))


if __name__ == "__main__":
    main()
