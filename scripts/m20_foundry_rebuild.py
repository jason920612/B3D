"""M20-A05 獨立重編。只複製快照，兩份候選封裝後逐一驗證及比較。"""
import argparse
from hashlib import sha256
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

import m20_native_support as support
from m20_tide import BASE, ROOT, check, files, read, sha, write

sys.path.insert(0, str(ROOT))
from b3d import m20_archive as archive
from b3d.m20 import digest
from m20_archive_check import difference
import m20_rebuild as rebuild
import m20_channel_faults as faults


def roots(name):
    check(name.isascii() and name.isalnum(), "Use an alphanumeric name")
    return BASE / (name + "-build"), BASE / (name + "-input"), BASE / name


def lock(folder, expected):
    snapshot = folder / "snapshot.json"
    check(sha(snapshot) == expected, "snapshot digest")
    check(read(folder / "profile.json") == {
        "profile": "breakwater", "previous": "breakwater", "snapshot_sha256": expected
    }, "expected Foundry profile")
    check(files(folder / "source") == read(snapshot), "source snapshot mismatch")
    check(not (folder / "python-input.json").exists(), "editor override")
    prior = read(ROOT / "docs/game/M20_BREAKWATER_INTEGRATION.json")
    check(sha(BASE / "breakwater/packages/index.json") ==
          prior["evidence_sha256"]["packages/index.json"], "prior index mismatch")


def prepare(first, second, expected):
    old = roots(first)[0]
    new, staging, output = roots(second)
    lock(old, expected)
    check(not any(p.exists() for p in (new, staging, output)), "Choose a fresh name")
    new.mkdir()
    for file in ("snapshot.json", "profile.json"):
        shutil.copyfile(old / file, new / file)
    shutil.copytree(old / "source", new / "source")
    lock(new, expected)
    check(not any((old / "source" / p).samefile(new / "source" / p)
                  for p in read(new / "snapshot.json")), "shared source files")
    print("copied", len(read(new / "snapshot.json")), "source files", expected)


def native_evidence(root, system, role):
    suffix = "" if role == "editor" else "-" + role
    folder = root / (system + suffix)
    check(not (folder / "origin.json").exists(), "adopted binaries are not a rebuild")
    log = folder / ".ninja_log"
    outputs = [row.split("\t")[3] for row in log.read_text(encoding="utf8").splitlines()
               if not row.startswith("#")]
    objects = sorted(p for p in outputs if p.endswith((".obj", ".o")))
    check(objects, (folder, "no native objects"))
    names = {"server": ["b3d-server", "b3d-client"], "editor": ["b3d-game", "b3d-island"],
             "sdk": ["b3d-sdk"], "install": ["b3d-install"]}[role]
    if system == "windows" and role == "editor":
        names.append("b3d-editor")
    products = [name + support.suffix(system) for name in names]
    check(set(products) <= set(outputs), (folder, "missing linker output"))
    commands = {}
    for stage in ("configure", "build"):
        records = list((root / "logs").glob(f"{system}-{role}-{stage}-*.json"))
        check(len(records) == 1, (folder, stage, "not a clean run"))
        history = read(records[0])
        check(history["returncode"] == 0, (folder, stage))
        args = history["argv"]
        native_dir = Path(args[args.index("-B" if stage == "configure" else "--build") + 1])
        check(native_dir.name == folder.name and native_dir.parent.name == root.name,
              (folder, "foreign output path"))
        if stage == "configure":
            source = Path(args[args.index("-S") + 1])
            check(source.is_relative_to(native_dir.parent / "source"), "foreign source")
        commands[stage] = [arg.replace(root.name, "<build>") for arg in args]
    cache = folder / "CMakeCache.txt"
    text = cache.read_text(encoding="utf8")
    check(root.name in text, "missing root in cache")
    compiler = next(row.split('"')[1] for p in (folder / "CMakeFiles").glob("*/CMakeCXXCompiler.cmake")
                    for row in p.read_text(encoding="utf8").splitlines()
                    if row.startswith("set(CMAKE_CXX_COMPILER_VERSION "))
    return dict(
        compiler_version=compiler,
        cmake_arguments_sha256=digest(commands),
        linked_binaries={p: sha(folder / p) for p in products},
        objects=len(objects),
        object_names_sha256=digest([p.replace(root.name, "<build>") for p in objects]),
        ninja_log_sha256=sha(log),
        cache_sha256=sha(cache),
        relocated_cache_sha256=sha256(text.replace(root.name, "<build>").encode()).hexdigest()
    )


def verify_locked_build(name, expected):
    root, staging, output = roots(name)
    lock(root, expected)
    records = {system: support.verify_build(root, system) for system in support.SYSTEMS}
    support.check_inputs(root, staging)
    ref = rebuild.reference(output / "packages/index.json")
    index = ref["index"]
    check(read(output / "rebuilt.json") == dict(release_id=index["release_id"], platforms=records,
                                               snapshot_sha256=expected), "native evidence mismatch")
    members = {}
    for (product, platform), package in ref["packages"].items():
        manifest = package["manifest"]
        check(manifest["plan_id"] == index["plan_id"] and manifest["worlds"] == index["worlds"],
              "manifest lock mismatch")
        members[platform.removesuffix("-x64"), product] = {
            row["path"]: row["sha256"] for row in manifest["files"]
        }
    support.verify_files(records, members, read(root / "snapshot.json"))
    plan_id = index["plan_id"]
    plan = read(output / "workspace/.b3d/game" / sha256(b"main").hexdigest() / "release" / (plan_id + ".json"))
    check(plan.pop("plan_id") == plan_id == digest(plan) and plan["base_revision"] == index["base_revision"],
          "plan mismatch")
    check(all(Path(p).resolve() == staging / platform.removesuffix("-x64")
              for platform, p in plan["parameters"]["build_dirs"].items()), "staging lock")
    native = {f"{system}-{role}": native_evidence(root, system, role)
              for system in support.SYSTEMS for role in ("editor", "server", "install", "sdk")}
    return ref, plan, native


def compare_one(key, packages, inputs, temp):
    product, platform = key
    pair = [ref["packages"][key] for ref in packages]
    row = rebuild.compare_packages(*pair, product)
    for label, source, package in zip(("A", "B"), inputs, pair):
        manifest = package["manifest"]
        check(all(w["source"] == "embedded" for w in manifest["worlds"].values()), "embedded worlds only")
        staged = rebuild.stage(source, temp / label, key, package["guide"], {})
        check(not difference(staged, rebuild.payload(package, product)), "payload does not match staging")
    # Only vary the plan. Recompute build_id, notices and the manifest from B's own files.
    metadata = {name: value for name, value in pair[1]["manifest"].items()
                if name not in {"build_id", "files", "manifest_version", "external_distribution",
                                "product", "platform"}}
    metadata["plan_id"] = pair[0]["manifest"]["plan_id"]
    target = temp / pair[1]["record"]["filename"]
    controlled = archive.pack(temp / "B" / platform / product, target, product, platform, metadata)
    row["artifact_ids"] = [p["record"]["artifact_id"] for p in pair]
    row["controlled_artifact_id"] = controlled["artifact_id"]
    row["same_with_first_plan"] = controlled["artifact_id"] == row["artifact_ids"][0]
    row["payload_count"] = [len(rebuild.payload(p, product)["files"]) for p in pair]
    row["component_counts"] = {component: sum(f["component"] == component for f in pair[0]["manifest"]["files"])
                               for component in sorted({f["component"] for f in pair[0]["manifest"]["files"]})}
    return row


def compare(first, second, expected, output):
    check(not output.exists(), "choose a fresh report")
    candidates = (first, second)
    builds, inputs, releases = zip(*(roots(n) for n in candidates))
    check(not any(a.samefile(b) for a, b in (builds, inputs, releases)), "shared directory")
    for system in support.SYSTEMS:
        for suffix in ("", "-server", "-sdk", "-install"):
            for file in ("CMakeCache.txt", ".ninja_log"):
                paths = [build / (system + suffix) / file for build in builds]
                check(not paths[0].samefile(paths[1]), "shared build record")
    check(not any((builds[0] / "source" / p).samefile(builds[1] / "source" / p)
                  for p in read(builds[0] / "snapshot.json")), "shared source")
    refs, plans, native = zip(*(verify_locked_build(n, expected) for n in candidates))
    keys = ("compiler_version", "cmake_arguments_sha256", "objects", "object_names_sha256",
            "relocated_cache_sha256")
    differences = {name: [k for k in keys if native[0][name][k] != native[1][name][k]]
                   for name in native[0]}
    indices = [r["index"] for r in refs]
    report = dict(snapshot_sha256=expected, source_files=len(read(builds[0] / "snapshot.json")),
                  previous_index_sha256=sha(BASE / "breakwater/packages/index.json"),
                  release_ids=[i["release_id"] for i in indices], index_sha256=[r["sha256"] for r in refs],
                  plan_ids=[i["plan_id"] for i in indices],
                  plan_differences=[f["path"] for f in rebuild.fields(*plans)],
                  index_metadata=rebuild.metadata(*indices, "packages"),
                  native=native, native_differences=differences, packages={}, external_distribution=False)
    with TemporaryDirectory(dir=BASE) as tmp:
        for key, package in refs[0]["packages"].items():
            name = package["record"]["filename"]
            row = compare_one(key, refs, inputs, Path(tmp))
            report["packages"][name] = row
            print(name, "payload differences", len(row["payload"]), "same plan", row["same_with_first_plan"])
    rows = report["packages"].values()
    report.update(same_payload=all(not r["payload"] for r in rows),
                  same_archives=all(r["same_archive"] for r in rows),
                  same_with_first_plan=all(r["same_with_first_plan"] for r in rows),
                  same_index=refs[0]["sha256"] == refs[1]["sha256"])
    write(output, report)
    check(not any(differences.values()), "build configuration differs, see report")
    check(report["same_payload"] and report["same_with_first_plan"], "rebuild differences, see report")


def negatives(name, manifest, pin, output):
    check(manifest and pin and sha(manifest) == pin, "expected a pinned delivery report")
    check(output and not output.exists(), "choose a fresh report")
    candidate = roots(name)[2]
    with TemporaryDirectory(dir=BASE) as tmp:
        isolated = Path(tmp)
        faults.subset(candidate, isolated, None)
        shutil.copyfile(manifest, isolated / "checked.json")
        result = faults.run(isolated, pin, BASE)
    check(result["release_id"] == read(candidate / "packages/index.json")["release_id"], "release changed")
    write(output, result)
    print(result["release_id"], list(result["cases"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("prepare", "compare", "faults"))
    parser.add_argument("--first", default="foundry")
    parser.add_argument("--second")
    parser.add_argument("--snapshot-sha256")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--manifest-sha256")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.step == "faults":
        return negatives(args.first, args.manifest, args.manifest_sha256, args.output)
    check(args.second and args.snapshot_sha256, "Missing --second or --snapshot-sha256")
    check(args.first.lower() != args.second.lower(), "Use two distinct names")
    if args.step == "prepare":
        prepare(args.first, args.second, args.snapshot_sha256)
    else:
        check(args.output is not None, "Missing --output")
        compare(args.first, args.second, args.snapshot_sha256, args.output)


if __name__ == "__main__":
    main()
