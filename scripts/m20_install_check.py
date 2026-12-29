"""M20 本機安裝實驗。預設用測試資料，可另傳入兩個本地候選包的解壓目錄與索引。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import uuid
import zipfile


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def door_asset(evidence, home):
    """Read only the second (moved-door) manifest and its locked dependencies."""
    assets, = (evidence/"workspace/.b3d/game").glob("*/assets")
    def read(folder, expected):
        assert len(expected)==64 and all(ch in "0123456789abcdef" for ch in expected)
        source=assets/folder/expected
        assert digest(source)==expected
        return json.loads(source.read_bytes())
    reference = json.loads((evidence/"instances.json").read_bytes())[1]["manifest"]
    manifest = read("manifests",reference)
    content = {group:{name:read("blocks",block)["value"] for name,block in members.items()}
               for group,members in manifest["blocks"].items()}
    assert content["nodes"]["tower_door"]["matrix"][3]==606
    dest=home/"tower_door.json"
    dest.write_bytes(encode(content))
    return dest


def fixture(home, tool, platform, n, broken=False):
    base = home / f"fixture-{n}"
    folder = base / "package"
    folder.mkdir(parents=True)
    binary = folder / ("b3d-sdk" + tool.suffix)
    if broken:
        binary.write_bytes(b"invalid executable for launch failure test")
    else:
        shutil.copyfile(tool, binary)
    binary.chmod(0o755)
    marker = folder / "version"
    marker.write_text(str(n), encoding="utf8")
    marker.chmod(0o644)
    manifest = folder / "manifest.json"
    manifest.write_bytes(encode({"product": "sdk", "platform": platform, "files": [
        {"path": path.name, "size": path.stat().st_size, "sha256": digest(path),
         "mode": path.stat().st_mode & 0o777} for path in (marker, binary)]}))
    index = {"packages": [{"product": "sdk", "platform": platform, "manifest_digest": digest(manifest)}]}
    index["release_id"] = hashlib.sha256(encode(index)).hexdigest()
    path = base / "index.json"
    path.write_bytes(encode(index))
    return path, folder


def parameters(pair):
    index, folder = map(Path, pair)
    manifest = json.loads((folder / "manifest.json").read_bytes())
    return {"product": manifest["product"], "platform": manifest["platform"],
            "release_id": json.loads(index.read_bytes())["release_id"],
            "index_path": str(index.resolve()), "source": str(folder.resolve()),
            "trusted_index_sha256": digest(index)}


def exercise(tool, home, report, old, new, test_build, content=None):
    root = home / "安裝 目錄"
    # The Windows editor also installs and verifies its private Python/Tk tree.
    install_timeout = 240 if old["platform"] == "windows-x64" and old["product"] == "editor" else 75
    report["install_timeout_seconds"] = install_timeout
    save = home / "玩家 進度" / "v1"
    save.parent.mkdir()
    save.write_bytes(encode({"world": "coast", "checkpoint": 3}))
    initial = digest(save)

    def call(op, p=None, *, error=None, crash=None, key=None, targets=None):
        q = {"protocol": "1.0", "operation": "game.install." + op, "request_id": str(uuid.uuid4()),
             "targets": targets or [str(root)], "parameters": p or {},
             "options": {"idempotency_key": key or str(uuid.uuid4())}}
        env = os.environ.copy()
        env.pop("B3D_INSTALL_CRASH", None)
        if crash:
            env["B3D_INSTALL_CRASH"] = crash
        r = subprocess.run([tool, "--json"], input=encode(q), capture_output=True, env=env,
                           timeout=install_timeout)
        case = {"request": q, "returncode": r.returncode, "stdout": r.stdout.decode("utf8", "replace"),
                "stderr": r.stderr.decode("utf8", "replace"), "crash": crash, "save": digest(save)}
        report["commands"].append(case)
        assert case["save"] == initial, case
        if crash:
            assert r.returncode == 91, case
            return
        data = json.loads(r.stdout)
        if error:
            assert r.returncode and data["error"]["code"] == error, case
            return
        assert not r.returncode and data["success"], case
        result = data["result"]["items"][0]
        assert all(i["verified"] for i in result["versions"].values()), case
        return result

    def current(expected):
        item = call("inspect")
        assert item["current"] == expected, item
        return item

    def play(item, *flags, error=None):
        executable = Path(item["versions"][item["current"]]["path"]) / ("b3d-player" + tool.suffix)
        modes = [] if "--migrate-save" in flags else ["--headless"]
        cmd = [str(executable), *modes, *map(str, flags)]
        proc = subprocess.run(cmd, cwd=home, capture_output=True, timeout=240)
        data = json.loads(proc.stdout)
        report.setdefault("game", []).append({"command":cmd,"release_id":item["current"],
            "code":proc.returncode,"result":data,"binary_sha256":digest(executable)})
        if error:
            assert proc.returncode != 0 and data["error"]["code"]==error,data
        elif "--migrate-save" in cmd:
            assert proc.returncode==0 and data["source_preserved"],data
        elif "--load" in cmd:
            assert proc.returncode == 0 and data["loaded"] and data["policy"]["status"] == "completed"
        else:
            assert proc.returncode == 1 and data["saved"] and data["policy"]["reason"] == "tick_budget"
        return data

    current(None)
    assert not root.exists()
    a, b = old["release_id"], new["release_id"]
    assert a != b and old["product"] == new["product"]
    first = dict(old, expected_release_id=None)
    update = dict(new, expected_release_id=a)
    installed = call("update", first, key="first")
    game = old["product"] == "player"
    old_format = json.loads((Path(old["source"])/"manifest.json").read_bytes()).get("save_format")
    new_format = json.loads((Path(new["source"])/"manifest.json").read_bytes()).get("save_format")
    migrate = game and (old_format,new_format)==("island.save.1","island.save.2")
    same_v2 = game and old_format == new_format == "island.save.2"
    if content:
        assert migrate, "The moved-door migration check requires player v1 and v2 packages"
    if game:
        assert migrate or old_format == new_format, "Unsupported player format transition"
        report["save_formats"] = [old_format, new_format]
        report["limits"][1] = ("real island.save.1 to .2, no downgrade" if migrate
                               else "real same-format copies only")
        save = save.with_name("old.json")
        extra = ["--content",content] if content else []
        play(installed, "--ticks", 300, "--save", save,*extra)
        initial = digest(save)
    assert call("update", first, key="first")["replayed"]
    call("update", update, key="first", error="IDEMPOTENCY_CONFLICT")
    call("update", first, error="REVISION_CONFLICT")
    call("update", dict(update, max_bytes=1), error="RESOURCE_EXHAUSTED")
    current(a)
    call("update", dict(update, trusted_index_sha256="0"*64), error="PERMISSION_DENIED")
    current(a)
    corrupt = home / "corrupt"
    shutil.copytree(new["source"], corrupt)
    victim = json.loads((corrupt / "manifest.json").read_bytes())["files"][0]["path"]
    with (corrupt / victim).open("ab") as output:
        output.write(b"!")
    call("update", dict(update, source=str(corrupt)), error="PERMISSION_DENIED")
    current(a)
    if report["fixture"]:
        bad = parameters(fixture(home, tool, first["platform"], 3, broken=True))
        call("update", dict(bad, expected_release_id=a), error="EXECUTION_FAILED")
        current(a)
    if test_build:
        for point in ("copying", "before_switch", "after_switch"):
            call("update", update, crash=point)
            item = current(b if point == "after_switch" else a)
            assert item["recovery"] == ("committed" if point == "after_switch" else "previous_preserved")
    else:
        call("update", update)
    new_install = current(b)
    assert set(new_install["versions"]) == {a, b}
    save2 = save.with_name("v2")
    if game:
        if migrate:
            previous = json.loads(save.read_bytes())
            session = previous["session"]
            assert previous["format"]==old_format
            play(new_install,"--migrate-save",save,save,error="REVISION_CONFLICT")
            assert digest(save)==initial
            # Retain a valid legacy checksum on semantically invalid edits.
            raw = save.read_bytes()
            edits=[(b'"driver":"p1"',b'"driver":"unknown"'),
                   (b'"stage":"equipped"',b'"stage":"completed"')]
            if content:
                edits.append((b'"center_m":[606.0,32.0,',b'"center_m":[605.0,32.0,'))
            for field,replacement in edits:
                assert raw.count(field)==1
                altered = raw.replace(field,replacement)
                body = altered.split(b'"session":',1)[1].rsplit(b',"sha256":',1)[0]
                broken = home/"broken.json"
                assert hashlib.sha256(raw.split(b'"session":',1)[1].rsplit(b',"sha256":',1)[0]).hexdigest()==previous["sha256"]
                broken.write_bytes(altered.replace(previous["sha256"].encode(),hashlib.sha256(body).hexdigest().encode()))
                play(new_install,"--migrate-save",broken,save2,error="INTEGRITY_ERROR")
                assert not save2.exists()
            result = play(new_install,"--migrate-save",save,save2)
            converted = json.loads(save2.read_bytes())
            assert converted["format"]==new_format and "session" not in converted
            assert result["session_digest"]==previous["sha256"]
            parts = converted["sections"]
            assert set(parts)=={"world","actors","quest","simulation","overrides"}
            assert {k:v for group in parts.values() for k,v in group.items()}==session
            if content:
                assert "tower_door" in parts["overrides"]["door_bindings"]
            report["migration"] = dict(before=initial,copy=digest(save2),tick=session["tick"],
                stage=session["stage"],world_id=session["world_id"],player_id=session["player_id"],
                references={key:session[key] for key in ("driver","fuse_owner","manifest_digest")},
                door_bindings=parts["overrides"].get("door_bindings"),source_format=old_format,
                destination_format=new_format)
            play(new_install,"--migrate-save",save,save2,error="REVISION_CONFLICT")
            assert digest(save2)==report["migration"]["copy"]
        else:
            shutil.copyfile(save,save2)
            assert digest(save2) == initial
            if same_v2:
                previous = json.loads(save.read_bytes())
                assert previous["format"] == old_format
                parts = previous["sections"]
                assert set(parts) == {"world","actors","quest","simulation","overrides"}
                assert parts["world"]["tick"] == 300 and parts["quest"]["stage"] == "equipped"
                report["same_format"] = dict(before=initial, copy=digest(save2),
                    tick=parts["world"]["tick"], stage=parts["quest"]["stage"],
                    world_id=parts["world"]["world_id"], player_id=parts["actors"]["player_id"])
        advanced = play(new_install, "--load", save2, "--save", save2)
        assert digest(save2) != initial and digest(save) == initial
        if migrate or same_v2:
            envelope = json.loads(save2.read_bytes())
            assert advanced["saved"] and envelope["format"] == new_format
            latest = envelope["sections"]
            assert latest["world"]["tick"]>parts["world"]["tick"] and latest["quest"]["stage"]=="completed"
            assert latest["world"]["world_id"] == parts["world"]["world_id"]
            assert latest["actors"]["player_id"] == parts["actors"]["player_id"]
            assert latest["overrides"]==parts["overrides"]
            assert play(new_install,"--load",save2)["digest"] == advanced["digest"]
            report["migration" if migrate else "same_format"].update(
                new_tick=latest["world"]["tick"],new_stage=latest["quest"]["stage"])
    else:
        save2.write_bytes(encode({**json.loads(save.read_bytes()), "checkpoint": 5}))
    progress = digest(save2)
    call("remove", {"expected_release_id": b, "release_id": b}, error="REVISION_CONFLICT")
    call("rollback", {"expected_release_id": b, "release_id": a})
    selected = current(a)
    if game:
        if migrate:
            play(selected,"--load",save2,error="REVISION_CONFLICT")
        reopened = play(selected, "--load", save)
        report["endpoints"] = {"upgraded": advanced["digest"], "rolled_back": reopened["digest"]}
        if same_v2:
            report["endpoints"]["old_reads_new"] = play(selected,"--load",save2)["digest"]
            assert digest(save2) == progress
    path = Path(selected["versions"][b]["path"])
    foreign = path / "unmanaged.txt"
    foreign.write_bytes(b"user")
    remove = {"expected_release_id": a, "release_id": b}
    call("remove", remove, error="PERMISSION_DENIED")
    assert foreign.read_bytes() == b"user"
    foreign.unlink()
    call("remove", remove)
    remaining = current(a)
    assert set(remaining["versions"]) == {a} and not path.exists()
    if migrate or same_v2:
        report["endpoints"]["after_removal"] = play(remaining, "--load", save)["digest"]
    assert digest(save2) == progress and digest(save) == initial
    report["save_digests"] = [initial, progress]
    if game:
        # Keep the exact comparison, but retain removal and save evidence even on mismatch.
        assert len(set(report["endpoints"].values())) == 1, report["endpoints"]
    report["passed"] = True


def from_candidates(base, home, product, pair=None):
    """Only for trusted output from m20_candidate.py --channels."""
    platform = "windows-x64" if os.name == "nt" else "linux-x64"
    if pair:
        first, second = pair
    else:
        first = base / "packages" / "index.json"
        second, = [p for p in (base / "workspace").glob(".b3d/game/*/release/*/index.json")
                   if digest(p) != digest(first)]
    pairs = []
    for i, index in enumerate((first, second)):
        row, = [pkg for pkg in json.loads(index.read_bytes())["packages"]
                if pkg["product"] == product and pkg["platform"] == platform]
        target = home / f"候選 {i}"
        target.mkdir()
        archive = index.parent / row["filename"]
        if digest(archive) != row["artifact_id"]:
            raise ValueError("Candidate digest mismatch")
        if platform == "windows-x64":
            with zipfile.ZipFile(archive) as z:
                z.extractall(target)
        else:
            with tarfile.open(archive) as t:
                t.extractall(target, filter="data")
        pairs.append((index, target))
    return pairs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("installer", type=Path, nargs="?")
    parser.add_argument("--candidates", type=Path, help="Trusted output of m20_candidate.py --channels")
    parser.add_argument("--pair", type=Path, nargs=2, help="Two trusted local index.json paths")
    parser.add_argument("--index-sha256", nargs=2, metavar=("OLD", "NEW"),
                        help="Verify both trusted index hashes before extracting --pair")
    parser.add_argument("--use-new-installer", action="store_true",
                        help="Run the verified production installer from the second --pair package")
    parser.add_argument("--product", choices=["sdk", "player", "server", "editor"], default="sdk")
    parser.add_argument("--door-edit",type=Path,help="M18 moved-door edit evidence directory")
    parser.add_argument("--old", nargs=2, metavar=("INDEX", "FOLDER"))
    parser.add_argument("--new", nargs=2, metavar=("INDEX", "FOLDER"))
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error("Do not disable assertions with -O")
    if args.use_new_installer and (args.installer or not args.pair):
        parser.error("--use-new-installer requires --pair and no external installer")
    if args.index_sha256:
        if not args.pair:
            parser.error("--index-sha256 requires --pair")
        for index, expected in zip(args.pair, args.index_sha256):
            if digest(index) != expected.lower():
                parser.error(f"Index SHA-256 mismatch: {index}")
    if bool(args.old) != bool(args.new):
        parser.error("Specify both --old and --new")
    if not args.candidates and not args.installer and not args.pair:
        parser.error("Specify installer or --candidates")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="b3d-m20-") as tmp:
        home = Path(tmp)
        installer_source = "external"
        if args.candidates or args.pair:
            args.old, args.new = from_candidates(args.candidates, home, args.product,args.pair)
            if not args.installer:
                installer_source = "new" if args.use_new_installer else "old"
                index, package = args.new if args.use_new_installer else args.old
                args.installer = package / ("b3d-install.exe" if os.name == "nt" else "b3d-install")
                manifest = package / "manifest.json"
                platform = "windows-x64" if os.name == "nt" else "linux-x64"
                row, = [p for p in json.loads(index.read_bytes())["packages"]
                        if p["product"] == args.product and p["platform"] == platform]
                assert digest(manifest) == row["manifest_digest"]
                file, = [f for f in json.loads(manifest.read_bytes())["files"] if f["path"] == args.installer.name]
                assert digest(args.installer) == file["sha256"]
        tool = args.installer.resolve()
        cap = json.loads(subprocess.check_output([tool, "capabilities"]))
        if installer_source != "external":
            assert cap["platform"] == platform and cap["test_build"] is False
        report = {"installer": str(tool), "sha256": digest(tool), "capabilities": cap, "fixture": not args.old,
                  "installer_source": installer_source, "commands": [], "passed": False,
                  "limits": ["local digest pin, no signature service", "synthetic save isolation only"]}
        old = parameters(args.old or fixture(home, tool, cap["platform"], 1))
        new = parameters(args.new or fixture(home, tool, cap["platform"], 2))
        report["index_pair"] = [{k:p[k] for k in ("release_id","index_path","trusted_index_sha256")}
                                for p in (old, new)]
        try:
            content=door_asset(args.door_edit,home) if args.door_edit else None
            if content:
                report["asset_sha256"]=digest(content)
            exercise(tool, home, report, old, new, cap["test_build"],content)
        finally:
            args.report.write_bytes(encode(report))
    print(f"Passed {len(report['commands'])} local checks. Report {args.report}")


if __name__ == "__main__":
    main()

