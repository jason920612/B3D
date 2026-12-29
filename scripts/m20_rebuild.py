"""把一至兩套 m20_refresh 輸出轉成 A05 八產品輸入，核對各自索引及完整封裝差異。"""
import argparse
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import m20, m20_archive as archive
from m20_archive_check import difference


def reference(path):
    archive._reject_link(path)
    raw = path.read_bytes()
    index = json.loads(raw)
    identity = index.pop("release_id")
    if m20.digest(index) != identity or index.get("external_distribution") is not False:
        raise ValueError("索引損壞或非本機候選。")
    matrix = set(m20.MATRIX)
    packages = {}
    for row in index["packages"]:
        key = row["product"], row["platform"]
        filename = row["filename"]
        archive._validate_name(filename)
        if key not in matrix or "/" in filename or row.get("external_distribution") is not False:
            raise ValueError(f"索引的產品、平台或包名無效 {filename}")
        matrix.remove(key)
        source = path.parent / filename
        manifest = archive.verify(source, row)
        expected = {item["path"]: item["sha256"] for item in manifest["files"]}
        attachments = {}
        guide = None
        for name, _, stream, _ in archive._members(source, key[1]):
            if name == "QUICKSTART.txt" or (name.startswith("notices/") and name.endswith(".json")):
                data = stream.read()
                if m20.digest(data) != expected[name]:
                    raise ValueError(f"核對期間變動 {filename} / {name}")
                if name == "QUICKSTART.txt":
                    guide = data
                else:
                    attachments[name] = json.loads(data)
        if guide is None:
            raise ValueError(f"缺少 QUICKSTART.txt {filename}")
        packages[key] = dict(record=row, manifest=manifest, guide=guide, attachments=attachments)
    if matrix:
        raise ValueError("需要兩平台完整八包。")
    index["release_id"] = identity
    return dict(path=str(path), sha256=m20.digest(raw), index=index, packages=packages)


def fields(left, right, prefix=""):
    """用 JSON Pointer 保留型別變更、遺失欄位和陣列順序。"""
    if m20.encode(left) == m20.encode(right):
        return []
    if type(left) is not type(right) or not isinstance(left, (dict, list)):
        return [{"path": prefix, "left": left, "right": right}]
    if isinstance(left, list):
        left, right = dict(enumerate(left)), dict(enumerate(right))
    changes = []
    for key in sorted(left.keys() | right.keys()):
        path = prefix + "/" + str(key).replace("~", "~0").replace("/", "~1")
        if key not in left:
            changes.append({"path": path, "right": right})
        elif key not in right:
            changes.append({"path": path, "left": left[key]})
        else:
            changes.extend(fields(left[key], right[key], path))
    return changes


def metadata(left, right, skip):
    groups = {"plan": {"plan_id", "base_revision"}, "worlds": {"worlds", "entry_world_id", "targets"}}
    groups["other"] = (left.keys() | right.keys()) - set.union(*groups.values()) - {skip}
    return {label: fields(*({k: row[k] for k in keys if k in row} for row in (left, right)))
            for label, keys in groups.items()}


def payload(package, product):
    return {"files": [f for f in package["manifest"]["files"] if f["component"] == product]}


def compare_packages(left, right, product):
    a, b = left["manifest"], right["manifest"]
    paths = [[f["path"] for f in manifest["files"]] for manifest in (a, b)]
    files = difference(a, b)
    changes = {"payload": [], "attachments": []}
    for change in files:
        category = ("payload" if any(f and f["component"] == product for f in
                                     (change["left"], change["right"])) else "attachments")
        changes[category].append(change)
    return {
        **changes, "manifest_metadata": metadata(a, b, "files"),
        "manifest_file_order": fields(*paths, prefix="/files"),
        "attachment_fields": fields(left["attachments"], right["attachments"]),
        "index_record": fields(left["record"], right["record"]),
        "same_archive": left["record"]["artifact_id"] == right["record"]["artifact_id"],
        "same_manifest": left["record"]["manifest_digest"] == right["record"]["manifest_digest"],
        "manifest_counts": [len(x) for x in paths],
        "unchanged_files": len(set(paths[0]) | set(paths[1])) - len(files),
    }


def content(index, assets):
    if all(row["source"] == "embedded" for row in index["worlds"].values()):
        return {}
    if not assets:
        raise ValueError("含外部世界時請提供 --assets，不能從原包補入世界。")
    revisions, data = m20.world_data(assets, index["targets"])
    for target, revision in revisions.items():
        if revision["source"] != "embedded" and revision != index["worlds"][target]:
            raise ValueError(f"世界版本與索引不符 {target}")
        if revision["source"] != index["worlds"][target]["source"]:
            raise ValueError(f"世界來源與索引不符 {target}")
    return data


def stage(source, destination, key, guide, worlds):
    product, system = key
    folder = source / system.removesuffix("-x64")
    archive._reject_link(folder)
    entries = m20.inputs(folder, product, system)
    generated = {"QUICKSTART.txt": guide}
    if product in {"player", "editor"}:
        generated.update(worlds)
    archive._names([*entries, *generated])
    target = destination / system / product
    target.mkdir(parents=True)
    for name, src in entries.items():
        if not src.is_file() or not src.resolve().is_relative_to(folder.resolve()):
            raise ValueError(f"缺檔或超出來源目錄 {src}")
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with src.open("rb") as original, path.open("xb") as copy:
            shutil.copyfileobj(original, copy)
    for name, data in generated.items():
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as stream:
            stream.write(data)
    collected = archive._collect(target, product, {"python_editor": product == "editor"})
    return {"files": archive._inventory(collected)}


def describe(source, index):
    info = source / "inputs.json"
    result = {"root": str(source), "refresh": None, "platforms": {}}
    if info.is_file():
        archive._reject_link(info)
        result["refresh"] = {"sha256": m20.file_digest(info), "argv": json.loads(info.read_bytes()).get("argv")}
    for platform in m20.PLATFORMS:
        folder = source / platform.removesuffix("-x64")
        archive._reject_link(folder)
        locks = {}
        for name in ("CMakeCache.txt", "b3d-modules.txt", "b3d-save-format.txt"):
            if (folder / name).is_file():
                archive._reject_link(folder / name)
                locks[name] = m20.file_digest(folder / name)
        version = ((folder / "b3d-save-format.txt").read_text("ascii").strip()
                   if "b3d-save-format.txt" in locks else "island.save.1")
        result["platforms"][platform] = {"marker_digests": locks, "save_format": version,
                                         "save_matches": version == index["compatibility"]["save"]}
    return result


def run(args):
    roots = [path.resolve(strict=True) for path in args.inputs]
    index_path = args.index.absolute()
    output = args.output.resolve()
    if output.exists() or args.output.is_symlink():
        raise FileExistsError(output)
    if len(roots) == 2 and (roots[0].is_relative_to(roots[1]) or roots[1].is_relative_to(roots[0])):
        raise ValueError("兩組輸入需位於不同且互不包含的目錄。")
    protected = [*roots, index_path.parent.resolve()]
    if args.rebuilt_index:
        protected.append(args.rebuilt_index.parent.resolve())
    protected.extend(p.resolve() for p in (args.assets, args.rebuilt_assets) if p)
    if any(output.is_relative_to(path) for path in protected):
        raise ValueError("請把輸出放在來源及原包目錄外。")
    first = reference(index_path)
    refs = {"A": first}
    if len(roots) == 2:
        refs["B"] = reference(args.rebuilt_index.absolute()) if args.rebuilt_index else first
    worlds = {label: content(ref["index"], args.rebuilt_assets if label == "B" and args.rebuilt_assets
                             else args.assets) for label, ref in refs.items()}
    inputs = {label: describe(root, refs[label]["index"]) for label, root in zip("AB", roots)}
    for label, info in inputs.items():
        ref = refs[label]
        info.update(index=ref["path"], index_sha256=ref["sha256"], release_id=ref["index"]["release_id"],
                    world_inputs=list(worlds[label]))
    report = {"release_id": first["index"]["release_id"], "command": sys.argv, "inputs": inputs, "packages": [],
              "fixed_from_reference": ["QUICKSTART.txt"], "world_inputs": list(worlds["A"]),
              "independent_compilation_verified": False}
    if args.rebuilt_index:
        a, b = first["index"], refs["B"]["index"]
        order = [[(row["product"], row["platform"]) for row in idx["packages"]] for idx in (a, b)]
        report["rebuilt_release_id"] = b["release_id"]
        report["index_metadata"] = metadata(a, b, "packages")
        report["index_package_order"] = fields(*order, prefix="/packages")
        report["same_index"] = first["sha256"] == refs["B"]["sha256"]
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        ready = Path(temp) / "ready"
        for key in first["packages"]:
            packages = {label: ref["packages"][key] for label, ref in refs.items()}
            builds = {label: stage(Path(info["root"]), ready / label, key, packages[label]["guide"], worlds[label])
                      for label, info in inputs.items()}
            against = {label: difference(payload(packages[label], key[0]), value)
                       for label, value in builds.items()}
            item = {"product": key[0], "platform": key[1],
                    "reference_count": len(payload(packages["A"], key[0])["files"]),
                    "against_reference": against,
                    "guide_sha256": {label: m20.digest(pkg["guide"]) for label, pkg in packages.items()},
                    "inventory_sha256": {label: m20.digest(value["files"]) for label, value in builds.items()}}
            if len(builds) == 2:
                item["between_inputs"] = difference(builds["A"], builds["B"])
            if args.rebuilt_index:
                item["between_packages"] = compare_packages(packages["A"], packages["B"], key[0])
            report["packages"].append(item)
            print(*key, {label: len(diff) for label, diff in against.items()}, flush=True)
        matches = (all(not diff for row in report["packages"] for diff in row["against_reference"].values())
                   and all(p["save_matches"] for x in inputs.values() for p in x["platforms"].values()))
        report["matches_reference_payload"] = matches
        if args.rebuilt_index:
            report["same_payload"] = all(not p["between_packages"]["payload"] for p in report["packages"])
            report["same_archives"] = all(p["between_packages"]["same_archive"] for p in report["packages"])
            matches = matches and report["same_index"] and report["same_archives"]
        (ready / "rebuild.json").write_bytes(archive._json(report))
        ready.rename(output)
    return 0 if matches else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, required=True, help="本機八包 index.json")
    parser.add_argument("--rebuilt-index", type=Path, help="B 的新八包 index.json，另核對兩組完整包差異")
    parser.add_argument("--inputs", type=Path, nargs="+", required=True, help="一或兩個 m20_refresh 輸出根")
    parser.add_argument("--output", type=Path, required=True, help="新目錄，內含 A、選用的 B 和 rebuild.json")
    parser.add_argument("--assets", type=Path, help="非內建世界的 assets 根目錄")
    parser.add_argument("--rebuilt-assets", type=Path, help="B 不同版本的 assets 根目錄")
    options = parser.parse_args()
    if len(options.inputs) > 2:
        parser.error("--inputs 僅接受一或兩個目錄。")
    if options.rebuilt_index and len(options.inputs) != 2:
        parser.error("--rebuilt-index 需要兩個 --inputs 目錄。")
    if options.rebuilt_assets and not options.rebuilt_index:
        parser.error("--rebuilt-assets 需要 --rebuilt-index。")
    try:
        raise SystemExit(run(options))
    except (OSError, ValueError, KeyError, StopIteration, m20.B3DError) as exc:
        parser.error(str(exc))
