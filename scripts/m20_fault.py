"""驗證 graphics 升級到 harbor 或指定可信索引的本機安裝故障回復。"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid

from m20_install_check import digest, encode, parameters


PINS = {
    "graphics": "e45935761d59e85402832d5f252f8f47995887fa6fdf83f8734e7f8e4972f812",
    "harbor": "91d0c72e940cf50c739692a395f331d0efc75ccbdfa43115b4f70c9135977512",
}
PLATFORM = "windows-x64" if os.name == "nt" else "linux-x64"
SUFFIX = ".exe" if os.name == "nt" else ""
PLAYER = "b3d-player" + SUFFIX
INSTALL = "b3d-install" + SUFFIX


def stage(temp, name, index_path, src, pin):
    """Copy only pinned members, restoring Linux modes in the private test root."""
    dest = temp / name
    dest.mkdir()
    index = dest / "index.json"
    shutil.copyfile(index_path, index)
    if digest(index) != pin:
        raise ValueError(f"Unexpected {name} index SHA-256")
    row, = [r for r in json.loads(index.read_bytes())["packages"]
            if r["product"] == "player" and r["platform"] == PLATFORM]
    folder = dest / "player"
    folder.mkdir()
    manifest = folder / "manifest.json"
    shutil.copyfile(src / "manifest.json", manifest)
    assert digest(manifest) == row["manifest_digest"]
    data = json.loads(manifest.read_bytes())
    assert data["platform"] == PLATFORM and data["product"] == "player"
    assert data["save_format"] == ("island.save.1" if name == "graphics" else "island.save.2")
    for f in data["files"]:
        out = folder / f["path"]
        assert out.resolve().is_relative_to(folder)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src / f["path"], out)
        assert digest(out) == f["sha256"] and out.stat().st_size == f["size"]
        if os.name != "nt":
            out.chmod(f["mode"])
    return parameters((index, folder))


def rejected_probe(temp, previous):
    """Synthetic local fixture. Its only file is deliberately not executable code."""
    folder = temp / "bad-probe"
    folder.mkdir()
    file = folder / PLAYER
    file.write_bytes(b"not a native player")
    file.chmod(0o755)
    data = dict(product="player", platform=PLATFORM)
    manifest = folder / "manifest.json"
    manifest.write_bytes(encode(dict(data, files=[dict(path=PLAYER, mode=0o755,
                              size=file.stat().st_size, sha256=digest(file))])))
    index = temp / "probe.json"
    index.write_bytes(encode({"packages": [dict(data, manifest_digest=digest(manifest))]}))
    index.write_bytes(encode(dict(json.loads(index.read_bytes()), release_id=digest(index))))
    return dict(parameters((index, folder)), expected_release_id=previous)


def run(args, temp, report):
    staged = []
    for name, pin in report["pins"].items():
        custom = name == "candidate"
        index = args.new_index if custom else args.base / name / "packages/index.json"
        src = args.new_player if custom and args.new_player else (
            index.parent.parent / "離線 測試" / PLATFORM / "player")
        report["inputs"][name] = dict(index=str(index.resolve()), player=str(src.resolve()))
        staged.append(stage(temp, name, index, src, pin))
    old, new = staged
    a, b = old["release_id"], new["release_id"]
    root = temp / "安裝 目錄"
    state = root / ".b3d-install/state.json"
    report["packages"] = [old, new]
    # Original runs keep using the graphics installer. For a new index, exercise
    # the installer that was actually distributed alongside that candidate.
    production = Path((new if args.new_index else old)["source"]) / INSTALL
    normal = "recovery" if args.recovery_installer else "package"
    report["installer_source"] = (str(args.recovery_installer.resolve()) if args.recovery_installer
                                  else "candidate" if args.new_index else "graphics")
    tools = {normal: args.recovery_installer.resolve() if args.recovery_installer else production}
    if args.fault_installer:
        target = temp / INSTALL
        shutil.copyfile(args.fault_installer, target)
        target.chmod(0o755)
        tools["fault"] = target
    env = os.environ.copy()
    env.pop("B3D_INSTALL_CRASH", None)
    for kind, tool in tools.items():
        cap = json.loads(subprocess.check_output([tool, "capabilities"], env=env, timeout=30))
        report[kind] = dict(sha256=digest(tool), capabilities=cap)
        assert cap["platform"] == PLATFORM and cap["test_build"] == (kind == "fault")
    supports_cleanup = "remove_recovery" in report[normal]["capabilities"]
    if args.recovery_installer or args.partial_removal or args.legacy_receipt:
        assert supports_cleanup, "Installer does not support removal recovery"
    if supports_cleanup:
        if args.fault_installer:
            assert ("remove_recovery" not in report["fault"]["capabilities"]) == args.legacy_receipt

    save = temp / "原始進度.json"
    copy = temp / "升級進度.json"
    protected = {}

    def check_saves():
        hashes = {p.name: digest(p) for p in protected}
        assert all(hashes[p.name] == v for p, v in protected.items())
        return hashes

    def call(label, op="inspect", *, params=None, error=None, crash=None, key=None):
        req = dict(protocol="1.0", operation="game.install." + op, targets=[str(root)],
                   parameters=params or {}, request_id=str(uuid.uuid4()),
                   options=dict(idempotency_key=key or str(uuid.uuid4())))
        kind = "fault" if crash else normal
        before = digest(state) if state.exists() else None
        proc = subprocess.run([tools[kind], "--json"], input=encode(req), cwd=temp,
                              env=dict(env, B3D_INSTALL_CRASH=crash) if crash else env,
                              capture_output=True, timeout=240)
        after = digest(state) if state.exists() else None
        record = dict(label=label, tool=kind, request=req, crash=crash, code=proc.returncode,
                      before=before, after=after, stderr=proc.stderr.decode("utf8", "replace"),
                      stdout=proc.stdout.decode("utf8", "replace"))
        report["commands"].append(record)
        record["saves"] = check_saves()
        if crash:
            assert proc.returncode == 91 and (before != after) == (crash in ("after_switch", "removing")), label
            return
        obj = json.loads(proc.stdout)
        assert obj["request_id"] == req["request_id"]
        if error:
            assert proc.returncode and obj["error"]["code"] == error and before == after, label
            return obj["error"]["details"]["items"][0]["error"]["details"]
        assert not proc.returncode and obj["success"], label
        item, = obj["result"]["items"]
        assert all(v["verified"] for v in item["versions"].values()), label
        if op == "inspect" or item.get("replayed"):
            assert before == after
        return item

    def inspect(label, current, versions, recovery):
        item = call(label)
        assert item["current"] == current and set(item["versions"]) == versions
        assert item["recovery"] == recovery
        assert item["path"] == item["versions"][current]["path"]
        disk = json.loads(state.read_bytes())
        assert disk["current"] == current and set(disk["versions"]) == versions
        for pkg in (old, new):
            if pkg["release_id"] in versions:
                path = Path(item["versions"][pkg["release_id"]]["path"])
                assert digest(path / "manifest.json") == digest(Path(pkg["source"]) / "manifest.json")
        report["checks"].append(dict(label=label, current=current, recovery=recovery,
                                     retained=item["retained"], journal=item["journal"],
                                     state=disk, saves=check_saves()))
        return item

    def play(item, *flags, code=0):
        player = Path(item["path"]) / PLAYER
        p = subprocess.run([player, *flags], capture_output=True, timeout=240, cwd=temp, env=env)
        result = json.loads(p.stdout)
        report["game"].append(dict(player=digest(player), release_id=item["current"],
                                   flags=list(map(str, flags)), result=result, code=p.returncode))
        assert p.returncode == code
        check_saves()
        return result

    first = call("first", "update", params=dict(old, expected_release_id=None))
    initial = play(first, "--headless", "--ticks", "300", "--save", save, code=1)
    assert initial["saved"] and initial["policy"]["reason"] == "tick_budget" and initial["tick"] == 300
    protected[save] = digest(save)
    update = dict(new, expected_release_id=a)
    clean = inspect("initial-state", a, {a}, "clean")
    assert clean["retained"] == []

    def reject(label, params, error):
        details = call(label, "update", params=params, error=error)
        item = inspect(label + "-preserved", a, {a}, "clean")
        assert item["journal"] == clean["journal"] and not item["retained"]
        return details

    bad = temp / "changed-index.json"
    bad.write_bytes(Path(new["index_path"]).read_bytes() + b"\n")
    reject("index-mismatch", dict(update, index_path=str(bad)), "PERMISSION_DENIED")
    partial = temp / "incomplete"
    shutil.copytree(new["source"], partial)
    (partial / PLAYER).unlink()
    reject("missing-player", dict(update, source=str(partial)), "PERMISSION_DENIED")
    shutil.copyfile(Path(new["source"]) / PLAYER, partial / PLAYER)
    (partial / PLAYER).chmod(0o755)
    with (partial / PLAYER).open("r+b") as f:
        byte = f.read(1)
        f.seek(0)
        f.write(bytes([byte[0] ^ 1]))
    reject("same-size-corruption", dict(update, source=str(partial)), "PERMISSION_DENIED")
    cost = reject("capacity-zero", dict(update, max_bytes=0), "RESOURCE_EXHAUSTED")
    needed = cost["required_bytes"]
    assert needed > 1 and cost["available_bytes"] == 0
    short = reject("capacity-minus-one", dict(update, max_bytes=needed-1), "RESOURCE_EXHAUSTED")
    assert short == dict(required_bytes=needed, available_bytes=needed-1)
    update["max_bytes"] = needed
    call("synthetic-probe-failure", "update", params=rejected_probe(temp, a), error="EXECUTION_FAILED")
    kept = inspect("failed-probe-preserved", a, {a}, "previous_preserved")
    assert kept["journal"][-1]["stage"] == "verified" and len(kept["retained"]) == 1

    def protect_removed(params, key):
        """Exercise refusal paths only inside the disposable root, before the successful retry."""
        nonlocal root, state
        def retained(label, wanted):
            before = {f.relative_to(removed): digest(f) for f in removed.rglob("*") if f.is_file()}
            reply = call(label, "remove", params=params, key=key)
            assert reply["replayed"] and reply["current"] == a and removed.name in reply["retained"]
            assert reply["cleanup"]["status"] == "retained" and reply["cleanup"]["reason"] in wanted, reply
            assert before == {f.relative_to(removed): digest(f) for f in removed.rglob("*") if f.is_file()}
            report.setdefault("refused", {})[label] = reply["cleanup"]["reason"]

        original_root = root
        root = original_root.rename(temp / "renamed-root")
        state = root / ".b3d-install/state.json"
        moved = call("moved-root", "remove", params=params, key=key)
        assert moved["cleanup"] == {"status":"not_attempted", "reason":"root_mismatch"}
        assert removed.name in moved["retained"]
        report.setdefault("refused", {})["moved-root"] = moved["cleanup"]["reason"]
        root = root.rename(original_root)
        state = root / ".b3d-install/state.json"
        call("key-conflict", "remove", params=dict(params,release_id=a), key=key,
             error="IDEMPOTENCY_CONFLICT")
        extra = removed / "user-save.json"
        extra.write_bytes(save.read_bytes())
        retained("user-save", {"changed_or_unmanaged_content"})
        extra.rename(temp / "preserved-save.json")
        assert digest(temp / "preserved-save.json") == digest(save)
        with (removed / "NOTICE.md").open("rb"):
            retained("open-file", {"active_reference", "unverified_identity_or_reference"})
        with subprocess.Popen([removed / INSTALL, "--json"], cwd=temp, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as busy:
            try:
                assert busy.poll() is None
                retained("running", {"active_or_unverifiable_reference", "active_reference"})
            finally:
                busy.communicate(b"{}", timeout=30)
        original = temp / "owned"
        removed.rename(original)
        shutil.copytree(original, removed)
        retained("replacement", {"identity_changed"})
        with (removed / "NOTICE.md").open("ab") as stream:
            stream.write(b"changed")
        retained("edited", {"changed_or_unmanaged_content"})
        removed.rename(temp / "preserved-replacement")
        original.rename(removed)

    def change(op, params, before, after, installed, remaining):
        key = "retry-" + op
        partial = args.partial_removal and op == "remove"
        if args.fault_installer:
            for point in (["copying"] if op == "update" else []) + ["before_switch", "removing" if partial else "after_switch"]:
                label = op + "-" + point
                call(label, op, params=params, crash=point, key=key)
                committed = point in ("after_switch", "removing")
                item = inspect(label + "-restart", after if committed else before,
                               remaining if committed else installed,
                               "committed" if committed else "previous_preserved")
                journal = item["journal"]
                stage = "copying" if point == "copying" else "verified" if op == "remove" else "probed"
                if point == "removing":
                    stage = "cleanup_started"
                    assert removed.name in item["retained"]
                    partial_files = {f.relative_to(removed):digest(f) for f in removed.rglob("*") if f.is_file()}
                    manifest = json.loads((removed / "manifest.json").read_bytes())
                    assert len(partial_files) == len(manifest["files"])
                assert journal[-1]["stage"] == stage and journal[-1]["operation"] == "game.install." + op
                disk = json.loads(state.read_bytes())
                assert (key in disk["requests"]) == committed
                tx = journal[-1]["transaction"]
                if op == "update":
                    assert (("version-" + tx) in item["retained"]) != committed
                    folder = state.parent / ("version-" + tx)
                    expected = Path(new["source"])
                    assert digest(folder / "manifest.json") == digest(expected / "manifest.json")
                    copied = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
                    report["checks"][-1]["copied_files"] = copied
                    if point == "copying":
                        assert copied == ["manifest.json"]
                    else:
                        assert copied == sorted(p.relative_to(expected).as_posix()
                                                for p in expected.rglob("*") if p.is_file())
                        assert all(digest(folder / p) == digest(expected / p) for p in copied)
                if committed:
                    assert disk["requests"][key]["transaction"] == tx
        recover = supports_cleanup and op == "remove" and not args.legacy_receipt and not partial
        if recover and args.fault_installer:
            protect_removed(params, key)
        active = call(op + "-retry", op, params=params, key=key)
        if recover:
            assert active["cleanup"]["status"] == "removed" and not removed.exists()
        elif args.legacy_receipt and op == "remove":
            assert active["cleanup"] == {"status":"not_attempted", "reason":"no_ownership_record"}
            report["legacy_cleanup"] = active["cleanup"]
        elif partial:
            assert active["cleanup"] == {"status":"not_attempted","reason":"cleanup_interrupted_manual_review"}
            report["partial_cleanup"] = active["cleanup"]
        assert bool(active.get("replayed")) == bool(args.fault_installer)
        receipt = call(op + "-repeat", op, params=params, key=key)
        assert receipt["replayed"] and receipt["receipt"] == active["receipt"]
        if recover:
            assert receipt["cleanup"]["reason"] == "already_confirmed"
        elif partial:
            assert partial_files == {f.relative_to(removed):digest(f) for f in removed.rglob("*") if f.is_file()}
        recovery = "committed" if args.fault_installer and not recover else "clean"
        return inspect(op + "-verified", after, remaining, recovery)

    active = change("update", update, a, b, {a}, {a, b})
    result = play(active, "--migrate-save", save, copy)
    assert result["source_preserved"] and result["session_digest"] == json.loads(save.read_bytes())["sha256"]
    advanced = play(active, "--headless", "--load", copy, "--save", copy)
    assert advanced["saved"] and advanced["loaded"] and advanced["policy"]["status"] == "completed"
    assert advanced["tick"] == 5207
    protected[copy] = digest(copy)
    assert play(active, "--headless", "--load", copy)["digest"] == advanced["digest"]
    old_item = change("rollback", dict(expected_release_id=b, release_id=a), b, a, {a, b}, {a, b})
    assert play(old_item, "--headless", "--load", save)["digest"] == advanced["digest"]
    removed = Path(old_item["versions"][b]["path"])
    last = change("remove", dict(expected_release_id=a, release_id=b), a, a, {a, b}, {a})
    if args.fault_installer and (not supports_cleanup or args.legacy_receipt or args.partial_removal):
        # Commit precedes physical cleanup. Inspect must report the disconnected directory.
        assert removed.name in last["retained"] and removed.is_dir()
        assert digest(removed / PLAYER) == digest(Path(new["source"]) / PLAYER)
    else:
        assert not removed.exists()
    assert play(last, "--headless", "--load", save)["digest"] == advanced["digest"]
    report.update(passed=True, save_sha256=check_saves(), endpoint=advanced["digest"],
                  physical_removal=not removed.exists(), retained=last["retained"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=Path(".runtime/m20"))
    parser.add_argument("--new-index", type=Path, help="新版 packages/index.json，啟用該包內的安裝器")
    parser.add_argument("--new-index-sha256", type=str.lower, help="從可信來源取得的完整索引 SHA-256")
    parser.add_argument("--new-player", type=Path, help="覆寫新版解壓玩家目錄，預設為候選根/離線 測試/<平台>/player")
    parser.add_argument("--fault-installer", type=Path, help="僅接受本機可信的測試版安裝器")
    parser.add_argument("--recovery-installer", type=Path, help="獨立建置、未開中斷點的新版安裝器")
    parser.add_argument("--legacy-receipt", action="store_true", help="以舊測試工具提交移除，驗證新版保留無證據目錄")
    parser.add_argument("--partial-removal", action="store_true", help="第一個清單檔案刪除後中斷，保留剩餘內容")
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    pin = args.new_index_sha256
    if args.new_index:
        if not pin or len(pin) != 64 or any(c not in "0123456789abcdef" for c in pin):
            parser.error("--new-index 需要 64 字元的 --new-index-sha256。")
    elif pin is not None or args.new_player:
        parser.error("--new-index-sha256 和 --new-player 需要 --new-index。")
    if args.legacy_receipt and not ((args.recovery_installer or args.new_index) and args.fault_installer):
        parser.error("--legacy-receipt 需要舊版 --fault-installer 與新版安裝器。")
    if args.partial_removal and (not (args.recovery_installer or args.new_index)
                                 or not args.fault_installer or args.legacy_receipt):
        parser.error("--partial-removal 需要新版 --fault-installer 與新版安裝器。")
    if not __debug__:
        parser.error("不可使用 -O 關閉檢查。")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    report = dict(platform=PLATFORM, passed=False, injected=bool(args.fault_installer),
                  pins={"graphics":PINS["graphics"], "candidate":pin} if args.new_index else PINS,
                  inputs={}, commands=[], checks=[], game=[])
    with args.report.open("x", encoding="utf-8") as out:
        try:
            with tempfile.TemporaryDirectory(prefix="m20-fault-") as tmp:
                run(args, Path(tmp).resolve(), report)
        except Exception as exc:
            report["passed"] = False
            report["exception"] = repr(exc)
            raise
        finally:
            json.dump(report, out, ensure_ascii=False, indent=2)
    print(f"Passed {len(report['commands'])} installer calls. Report {args.report}")


if __name__ == "__main__":
    main()
