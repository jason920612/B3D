"""核對發行候選產品檔差異，獨立列出封裝資料變更。"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from b3d import m20_archive as archive
from b3d.m20 import digest


def inventory(path):
    index = json.loads(path.read_bytes())
    rid = index.pop("release_id")
    if digest(index) != rid:
        raise ValueError("發行索引摘要不同。")
    products = {}
    for package in index["packages"]:
        name = package["filename"]
        archive._validate_name(name)
        if "/" in name or name in products:
            raise ValueError("封裝檔名不合法或重複。")
        manifest = archive.verify(path.parent/name,package)
        products[name] = {row["path"]:row for row in manifest["files"]}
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
