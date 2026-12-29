"""M20-A07 以實際封裝的更新器和實際存檔驗證失敗後的離線續玩。"""
import argparse
from datetime import datetime, timedelta, timezone
import re
import json
from pathlib import Path
import platform
import tarfile
from tempfile import TemporaryDirectory
from threading import Thread
import zipfile

from check_m20_update import (BASE, PLATFORM, PROJECT, SUFFIX, Handler, TestServer,
                              check, digest, run, test_tls)
from m20_tuf_fixture import CryptoSigner, Metadata, Root, _repository, create_fixture


def paired_fixture(home, previous, current):
    if (previous, current) == ("graphics", "beacon"):
        return create_fixture(parent=home)
    # 選定的兩個歷史版本共用同一份臨時信任根，錯簽案例使用目的版的原始套件。
    now = datetime.now(timezone.utc).replace(microsecond=0)
    root = Metadata(Root(expires=now + timedelta(hours=3), consistent_snapshot=True))
    signers = {role: CryptoSigner.generate_ed25519() for role in root.signed.roles}
    for role, signer in signers.items():
        root.signed.add_key(signer.public_key, role)
    root.sign(signers["root"])
    public = root.to_bytes()
    bootstrap = home / "root.json"
    bootstrap.write_bytes(public)
    repos = {}
    for version, name in enumerate((previous, current, "invalid"), 1):
        dest = home / "repos" / name
        fault = "invalid" if name == "invalid" else None
        source = BASE / (current if fault else name) / "packages"
        _repository(dest, source, version, signers, public, now, fault)
        repos[name] = str(dest)
    return {"root": str(bootstrap), "repositories": repos}


class PlayerHandler(Handler):
    def do_GET(self):
        if not self.server.cut or self.path != self.server.package:
            return super().do_GET()
        source = Path(self.server.repositories[self.server.active]) / self.path[1:]
        size = source.stat().st_size
        span = self.headers.get("Range")
        bounds = re.fullmatch(r"bytes=0-(\d+)", span or "")
        if not bounds or not 65536 <= int(bounds[1]) < size:
            return self.send_error(416)
        with source.open("rb") as stream:
            first = stream.read(65536)
        self.server.requests.append(dict(repo=self.server.active, path=self.path, status=206,
                                         range=span, tls=self.connection.version(), sent=len(first)))
        self.send_response(206)
        self.send_header("Content-Length", str(int(bounds[1])+1))
        self.send_header("Content-Range", f"bytes 0-{bounds[1]}/{size}")
        self.end_headers()
        self.wfile.write(first)
        self.close_connection = True


def unpack(directory, home, report, pin):
    name = f"b3d-update-{PLATFORM}" + (".zip" if SUFFIX else ".tar.gz")
    archive = directory / name
    manifest = directory / "manifest.json"
    report["bundle_manifest_sha256"] = digest(manifest)
    if pin:
        check(report["bundle_manifest_sha256"] == pin, "Updater manifest mismatch")
    row = json.loads(manifest.read_bytes())["products"][name]
    check(archive.stat().st_size == row["size"] and digest(archive) == row["sha256"], "Archive mismatch")
    dest = home / "updater"
    dest.mkdir()
    if SUFFIX:
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(dest)
    else:
        with tarfile.open(archive) as bundle:
            bundle.extractall(dest, filter="data")
    updater = dest / "b3d-update" / ("b3d-update"+SUFFIX)
    check(sum(p.is_file() for p in dest.rglob("*")) == row["files"], "Archive inventory mismatch")
    check(digest(updater) == row["executable_sha256"], "Executable mismatch")
    report.update(archive=str(archive), package=row)
    return updater


def exercise(args, home, report):
    previous, current = args.previous, args.current
    pins = {previous: args.previous_index_sha256, current: args.index_sha256}
    report["expected"] = dict(indices=pins, bundle_manifest_sha256=args.bundle_manifest_sha256)
    updater = unpack(args.bundle.resolve(), home, report, args.bundle_manifest_sha256)
    releases = {}
    for name in (previous, current):
        index = BASE / name / "packages/index.json"
        if pins[name]:
            check(digest(index) == pins[name], name+" index SHA-256 mismatch")
        data = json.loads(index.read_bytes())
        row, = [p for p in data["packages"] if p["product"] == "player" and p["platform"] == PLATFORM]
        releases[name] = dict(release_id=data["release_id"], index_sha256=digest(index), **row)
    old, new = (releases[name]["release_id"] for name in (previous, current))
    check(old != new, "Expected distinct releases")
    report["releases"] = releases
    source = previous if args.installer_source == "previous" else current
    folder = BASE / source / "離線 測試" / PLATFORM / "player"
    manifest = folder / "manifest.json"
    check(digest(manifest) == releases[source]["manifest_digest"], "Manifest mismatch")
    installer = folder / ("b3d-install"+SUFFIX)
    pin, = [f["sha256"] for f in json.loads(manifest.read_bytes())["files"] if f["path"] == installer.name]
    check(digest(installer) == pin, "Installer mismatch")
    report["installer"] = dict(source=source, path=str(installer), release_id=releases[source]["release_id"],
                               manifest_digest=digest(manifest), sha256=pin)
    fixture = paired_fixture(home, previous, current)
    root = Path(fixture["root"])
    context, ca = test_tls(home, report)
    target, cache = home/"海岸 安裝", home/"cache"
    state = target / ".b3d-install/state.json"
    progress = home / "原始 進度.json"
    address = ("127.0.0.1", 0)
    report.update(installer_sha256=pin, root_sha256=digest(root))

    def update(label, repo, *options):
        nonlocal address
        # 每次只在更新器執行時開放同一 URL。返回時關閉 socket，之後才讀檔試玩。
        with TestServer(address, PlayerHandler) as server:
            address = server.server_address
            server.socket = context.wrap_socket(server.socket, server_side=True)
            server.repositories = fixture["repositories"]
            server.active = repo
            server.alerts = report["tls"]["alerts"]
            server.requests = report["http"][label] = []
            server.cut = label == "interrupted"
            server.package = "/targets/{artifact_id}.{filename}".format(**releases[current])
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                code, reply = run(report, label, [
                    updater, "update", "--repository", f"https://127.0.0.1:{address[1]}/",
                    "--root", root, "--root-sha256", report["root_sha256"], "--cache", cache,
                    "--product", "player", "--installer", installer, "--installer-sha256", pin,
                    "--expected-release-id", "none" if label == "install" else old,
                    "--release-id", old if label == "install" else new,
                    "--idempotency-key", "retry" if label == "interrupted" else label,
                    "--target", target, *options], ca=ca, cwd=home)
            finally:
                server.shutdown()
                thread.join()
        report["stopped_before_play"].append(label)
        check(reply["success"] is (code == 0), label+" exit status")
        return reply

    def inspect(label, expected, *, both=False):
        request = dict(protocol="1.0", request_id=label, operation="game.install.inspect",
                       parameters={}, targets=[str(target)])
        code, data = run(report, label+"-inspect", [installer, "--json"], stdin=request)
        check(code == 0 and data["success"], label+" inspect")
        item, = data["result"]["items"]
        check(item["current"] == expected and not item["retained"] and item["recovery"] == "clean",
              label+" unexpected installation state")
        versions = {old, new} if both or expected == new else {old}
        check(set(item["versions"]) == versions, label+" installed versions")
        for row in releases.values():
            info = item["versions"].get(row["release_id"])
            if info is not None:
                check(info["verified"] and info["manifest_digest"] == row["manifest_digest"] and
                      info["trusted_index_sha256"] == row["index_sha256"], label+" installed bytes")
        exe = Path(item["path"]) / ("b3d-player"+SUFFIX)
        check(exe.resolve().is_relative_to(target), label+" player path")
        installed = exe.parent / "manifest.json"
        check(digest(installed) == item["versions"][expected]["manifest_digest"], label+" player manifest")
        files = {f["path"]: f["sha256"] for f in json.loads(installed.read_bytes())["files"]}
        check(digest(exe) == files[exe.name], label+" player executable")
        check(digest(exe.parent / installer.name) == files[installer.name], label+" bundled installer")
        report.setdefault("installed", {})[label] = dict(path=str(exe), player_sha256=files[exe.name],
                                                        installer_sha256=files[installer.name])
        return exe

    check(update("install", previous)["success"], "Initial installation")
    player = inspect("install", old)
    code, start = run(report, "save", [player, "--headless", "--ticks", 300, "--save", progress], cwd=home)
    saved = json.loads(progress.read_bytes())
    if saved["format"] == "island.save.1":
        world = quest = saved["session"]
    else:
        check(saved["format"] == "island.save.2", "Unsupported save format")
        world, quest = saved["sections"]["world"], saved["sections"]["quest"]
    check(code == 1 and start["saved"] and start["policy"]["reason"] == "tick_budget" and
          world["tick"] == 300 and quest["stage"] == "equipped", "Expected a real unfinished save")
    report["save_format"] = saved["format"]
    initial = report["initial"] = dict(state=digest(state), save=digest(progress), player=digest(player),
                                       tick=start["tick"], stage=start["observation"]["stage"])

    def resume(label, expected, *, rolled_back=False):
        exe = inspect(label, expected, both=rolled_back)
        before = dict(state=digest(state), save=digest(progress), player=digest(exe))
        if expected == old:
            check(exe == player and before["player"] == initial["player"], label+" player changed")
            if not rolled_back:
                check(before["state"] == initial["state"], label+" state changed")
        else:
            check(before["state"] != initial["state"] and exe != player, "No upgrade")
            report["player_binary_changed"] = before["player"] != initial["player"]
        check(before["save"] == initial["save"], label+" save changed")
        code, result = run(report, label+"-offline", [exe, "--headless", "--load", progress], cwd=home)
        obs = result["observation"]
        check(code == 0 and result["loaded"] and result["policy"]["status"] == "completed"
              and obs["stage"] == "completed" and obs["returned"] and result["tick"] > initial["tick"],
              label+" failed to finish")
        after = dict(state=digest(state), save=digest(progress), player=digest(exe))
        check(before == after, label+" offline play modified the installation or save")
        report["outcomes"][label] = dict(current=expected, before=before, after=after,
                                        tick=result["tick"], digest=result["digest"])
        return exe

    for label, repo, error in [("budget", current, "RESOURCE_EXHAUSTED"),
                               ("signature", "invalid", "PERMISSION_DENIED"),
                               ("interrupted", current, "EXECUTION_FAILED")]:
        reply = update(label, repo, *(["--max-bytes", "1"] if label == "budget" else []))
        check(not reply["success"] and reply["error"]["code"] == error, label+" wrong rejection")
        requests = report["http"][label]
        payloads = [r for r in requests if r["path"].endswith(releases[current]["filename"])]
        detail = reply["error"]["details"]
        if label == "budget":
            check(not payloads and detail["required_bytes"] > 1, "Budget did not stop the transfer")
        elif label == "signature":
            check(detail["reason"] == "UnsignedMetadataError" and
                  not any(r["path"].startswith("/targets/") for r in requests), "Invalid signature accepted")
        else:
            check(reply["error"]["retryable"] and len(payloads) == 1 and
                  payloads[0]["sent"] == detail["downloaded_bytes"] == 65536, "Transfer was not interrupted")
            interrupted_range = payloads[0]["range"]
        resume(label, old)

    retry = update("retry", current)
    check(retry["success"], "Upgrade failed")
    transfer = retry["result"]["transfer"]
    check(transfer["downloaded_bytes"] + transfer["reused_bytes"] == releases[current]["size"] and
          any(r["range"] == interrupted_range and r["status"] == 206 for r in transfer["request_log"]),
          "Failed to redownload the incomplete chunk")
    upgraded = resume("retry", new)
    check(len({report["outcomes"][k]["digest"] for k in ("budget","signature","interrupted")}) == 1,
          "Original player replay diverged")
    if args.rollback:
        advanced = home / "新版 進度.json"
        code, result = run(report, "advance", [upgraded, "--headless", "--load", progress,
                                               "--save", advanced], cwd=home)
        check(code == 0 and result["loaded"] and result["saved"] and
              result["digest"] == report["outcomes"]["retry"]["digest"] and
              result["observation"]["stage"] == "completed", "New player did not save its progress")
        advanced_sha = digest(advanced)
        check(advanced_sha != initial["save"] and digest(progress) == initial["save"],
              "Old and new saves were not kept separate")
        code, replay = run(report, "reopen", [upgraded, "--headless", "--load", advanced], cwd=home)
        check(code == 0 and replay["loaded"] and replay["digest"] == result["digest"],
              "Could not reopen the new save")
        request = dict(protocol="1.0", request_id="rollback", operation="game.install.rollback",
                       parameters=dict(expected_release_id=new, release_id=old), targets=[str(target)],
                       options=dict(idempotency_key="offline-rollback"))
        code, data = run(report, "rollback", [installer, "--json"], stdin=request, cwd=home)
        check(code == 0 and data["success"], "Native rollback failed")
        resume("rollback", old, rolled_back=True)
        check(report["outcomes"]["rollback"]["digest"] == report["outcomes"]["budget"]["digest"]
              and digest(advanced) == advanced_sha and digest(progress) == initial["save"],
              "Old player diverged or rollback modified a save")
        report["rollback"] = dict(advanced_save_sha256=advanced_sha, original_save_sha256=initial["save"],
                                  new_tick=result["tick"], old_tick=initial["tick"], versions_verified=2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=PROJECT/"dist/B3D-M20-updater-17b4d51a",
                        help="本機已信任的更新器封裝目錄")
    parser.add_argument("--previous", default="graphics", help=".runtime/m20 下的原玩家版本目錄名")
    parser.add_argument("--current", default="beacon", help=".runtime/m20 下的升級版本目錄名")
    parser.add_argument("--index-sha256", help="升級版本的預期索引 SHA-256")
    parser.add_argument("--previous-index-sha256", help="原玩家版本的預期索引 SHA-256")
    parser.add_argument("--bundle-manifest-sha256", help="原封更新器 manifest.json 的預期 SHA-256")
    parser.add_argument("--installer-source", choices=("previous", "current"), default="current",
                        help="全程使用原版或目的版隨附的安裝器")
    parser.add_argument("--rollback", action="store_true", help="另存新版進度並離線回退，檢查兩版存檔")
    parser.add_argument("--report", type=Path, required=True, help="尚未建立的報告檔")
    args = parser.parse_args()
    if args.previous == args.current or any(name == "invalid" or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name)
                                            for name in (args.previous, args.current)):
        parser.error("請指定兩個不同的本機候選目錄名")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    report = dict(platform=PLATFORM, host=platform.platform(), passed=False, http={}, commands=[],
                  stopped_before_play=[], outcomes={})
    with args.report.open("x", encoding="utf8") as output:
        try:
            with TemporaryDirectory(prefix="b3d-save-update-") as tmp:
                exercise(args, Path(tmp).resolve(), report)
            report["passed"] = True
        except Exception as exc:
            report["failure"] = repr(exc)
            raise
        finally:
            json.dump(report, output, ensure_ascii=False, indent=2)
    print(json.dumps(report["outcomes"], indent=2))


if __name__ == "__main__":
    main()
