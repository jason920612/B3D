"""核對發行候選產品檔差異，獨立列出封裝資料變更。"""
import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from b3d import m20_archive as archive
from b3d.m20 import digest


def qa_targets(index):
    """交付測試使用內建入口的單世界或三世界樣本。"""
    targets, worlds = index["targets"], index["worlds"]
    if (targets not in (["coast"], ["coast", "gate", "lamp"]) or
            index["entry_world_id"] != "coast" or sorted(worlds) != targets):
        raise ValueError("驗收世界集合或入口不符。")
    for name, spec in worlds.items():
        embedded = name == "coast"
        valid_content = ("content_sha256" not in spec if embedded else
                         re.fullmatch("[0-9a-f]{64}", spec.get("content_sha256", "")))
        if (not valid_content or not re.fullmatch("[0-9a-f]{64}", spec["world_revision"]) or
                spec["source"] != ("embedded" if embedded else "game.asset.compile")):
            raise ValueError("世界來源或摘要不符 " + name)
    return targets


def check_world_manifest(index, manifest, files):
    if (manifest["entry_world_id"] != index["entry_world_id"] or
            manifest["worlds"] != index["worlds"]):
        raise ValueError("封裝世界與發行索引不同。")
    expected = {}
    if manifest["product"] in ("player", "editor"):
        expected = {"worlds/" + digest(name.encode()) + ".json": row["content_sha256"]
                    for name, row in index["worlds"].items() if name != "coast"}
    data = {name: row["sha256"] for name, row in files.items() if name.startswith("worlds/")}
    if sorted(manifest["asset_sources"]) != sorted(expected) or data != expected:
        raise ValueError("封裝世界內容或檔案摘要不同。")


def inventory(path, *, qa_worlds=False):
    index = json.loads(path.read_bytes())
    rid = index.pop("release_id")
    if digest(index) != rid:
        raise ValueError("發行索引摘要不同。")
    if qa_worlds:
        qa_targets(index)
    products = {}
    for package in index["packages"]:
        name = package["filename"]
        archive._validate_name(name)
        if "/" in name or name in products:
            raise ValueError("封裝檔名不合法或重複。")
        manifest = archive.verify(path.parent/name,package)
        products[name] = {row["path"]:row for row in manifest["files"]}
        if qa_worlds:
            check_world_manifest(index, manifest, products[name])
    return rid,products


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous",type=Path)
    parser.add_argument("current",type=Path)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--editor-host-only",action="store_true")
    args=parser.parse_args()
    old_id,old=inventory(args.previous)
    new_id,new=inventory(args.current)
    if old.keys()!=new.keys():
        raise ValueError("產品組合不同。")
    report=dict(previous=old_id,current=new_id,packages={})
    changed=[]
    for name in sorted(old):
        refs=old[name]
        candidate=new[name]
        paths=refs.keys()|candidate.keys()
        changes=[dict(path=k,old=refs.get(k),new=candidate.get(k)) for k in sorted(paths)
                 if refs.get(k)!=candidate.get(k)]
        metadata=[row for row in changes if row["path"].startswith("notices/")]
        payload=[row for row in changes if row not in metadata]
        changed.extend((name,row["path"]) for row in payload)
        report["packages"][name]=dict(product_changes=payload,notice_changes=metadata,
                                      unchanged_files=len(paths)-len(changes))
    report["editor_host_only"]=changed==[("b3d-editor-windows-x64.zip",".runtime/game/build/b3d-game.exe")]
    with args.output.open("x",encoding="utf-8") as out:
        json.dump(report,out,ensure_ascii=False,indent=2)
    print(changed)
    if args.editor_host_only and not report["editor_host_only"]:
        raise ValueError("有其他產品檔變更，請另作驗證。")


if __name__=="__main__":
    main()
