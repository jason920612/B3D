"""Exercise M20-A05 in a disposable, offline workspace, using no publication credentials."""
import argparse
from functools import partial
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import zipfile

from m20_candidate import call, game, store, B3DError, file_digest
from m20_compare import qa_targets
from b3d import m20


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def subset(source, directory, omit):
    # Only copy fixed test paths. Never traverse names supplied by the evidence manifest.
    for name in ("archive-check","evidence","door-cross","trace-windows","trace-linux",
                 "sdk-windows","sdk-linux","lamp-win","lamp-linux","route-win","route-linux",
                 "host-win","host-linux","host-server-win","host-server-linux","cross-builtin",
                 "cross-edited","host-negative","packages"):
        if name==omit:
            continue
        root = source/name
        for path in root.rglob("*"):
            relative = path.relative_to(source)
            if not path.is_file() or not path.resolve().is_relative_to(source):
                continue
            if not (name.startswith("host-") or name=="packages" or
                    path.suffix in (".json",".bmp",".txt")):
                continue
            target = directory/relative
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(path,target)
    for path in source.glob("*.json"):
        if path.resolve().is_relative_to(source):
            shutil.copyfile(path,directory/path.name)


def damage(original, output, case):
    victim = "notices/nlohmann/LICENSE.MIT" if case=="missing_license" else "b3d-player.exe"
    with zipfile.ZipFile(original) as src, zipfile.ZipFile(output, "w") as dst:
        require(src.namelist().count(victim)==1, victim)
        for item in src.infolist():
            data = src.read(item)
            if item.filename==victim:
                if case=="missing_license":
                    continue
                data = bytes([data[0]^1])+data[1:]
            dst.writestr(item,data)
    return victim


def rejected(invoke, op, params, code):
    try:
        invoke(op,params)
    except B3DError as exc:
        require(exc.code==code, (op, exc.code, exc.details))
        return {"code":exc.code, "details":exc.details}
    raise ValueError("Unexpected success: "+op)


def run(source, trusted, parent):
    manifest = source/"checked.json"
    require(file_digest(manifest)==trusted, "evidence digest")
    evidence = json.loads(manifest.read_bytes())
    index_path = source/"packages/index.json"
    require(file_digest(index_path)==evidence["evidence_sha256"]["packages/index.json"], "index")
    idx = json.loads(index_path.read_bytes())
    rid = idx["release_id"]
    targets = qa_targets(idx)
    require(idx["external_distribution"] is False and
            rid==evidence["release_id"] and len(idx["packages"])==8, "local release")
    params = dict(release_id=rid)
    results = {}
    with TemporaryDirectory(dir=parent) as tmp:
        home = Path(tmp).resolve()
        ws = home/"workspace"
        store.init(ws,"release")
        target = game.data_root(ws,"main")/"release"/rid
        target.mkdir(parents=True)
        for row in idx["packages"]:
            name = row["filename"]
            require(Path(name).name==name and ":" not in name, "filename")
            shutil.copyfile(source/"packages"/name, target/name)
        shutil.copyfile(index_path,target/"index.json")
        invoke = partial(call, ws, targets=targets)
        if len(targets) > 1:
            rejected(partial(call, ws, targets=["coast"]), "inspect", params, "INVALID_ARGUMENT")
        full = dict(params,evidence_dir=str(source),evidence_manifest_sha256=trusted)
        complete = invoke("verify",full)["report"]
        require(complete["preview"] and not complete["stable"] and len(complete["items"])==8 and
                all(x["machine"]=="local" for x in complete["items"]), "control matrix")
        initial = invoke("promote",dict(params,channel="preview",expected_generation=0,
                                         expected_release_id=None))["event"]
        require(initial["generation"]==1 and initial["release_id"]==rid and
                initial["targets"]==targets, "preview control")
        before = invoke("inspect",params)["channels"]
        require(before == [initial], "unexpected preview history")
        damaged = target/"b3d-player-windows-x64.zip"
        original = source/"packages"/damaged.name
        for case in ("missing_license","modified_member","missing_machine"):
            if case=="missing_machine":
                subset(source,home/"missing","sdk-linux")
                request = dict(full,evidence_dir=str(home/"missing"))
                victim = "sdk-linux/report.json"
            else:
                victim = damage(original,damaged,case)
                request = params
            failure = rejected(invoke,"verify",request,"EXECUTION_FAILED")
            report = failure["details"]["report"]
            require(not report["preview"] and not report["stable"], "fault accepted")
            cells = {(r["platform"],r["product"]):r for r in report["items"]}
            require(len(cells)==8,"matrix")
            if case=="missing_machine":
                require(cells["linux-x64","sdk"]["machine"]=="missing" and
                        sum(r["machine"]=="local" for r in cells.values())==7,"missing evidence")
            else:
                require(cells["windows-x64","player"]["archive"]=="failed","file defect")
                # Restore exactly before trying promotion, so stale acceptance would be visible.
                shutil.copyfile(original,damaged)
            preview = rejected(invoke,"promote",dict(params,channel="preview",expected_generation=1,
                                                 expected_release_id=rid),"EXECUTION_FAILED")
            stable = rejected(invoke,"promote",dict(params,channel="stable",expected_generation=0,
                                                expected_release_id=None),"PERMISSION_DENIED")
            after = invoke("inspect",params)["channels"]
            require(after==before,"channel changed")
            results[case]=dict(victim=victim,report=report,preview=preview["code"],stable=stable["code"],
                               history_digest=m20.digest(after))
            require(invoke("verify",full)["report"]["preview"],"control restore")
        return dict(release_id=rid,manifest_sha256=trusted,initial_history_digest=m20.digest(before),
                    cases=results,passed=True,stable=False,scope="disposable local preview")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate",type=Path)
    parser.add_argument("--manifest-sha256",required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    report=run(args.candidate.resolve(),args.manifest_sha256,args.output.parent)
    with args.output.open("x",encoding="utf8") as out:
        json.dump(report,out,ensure_ascii=False,indent=2)
    print(report["release_id"],list(report["cases"]))
