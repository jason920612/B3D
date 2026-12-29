"""M20-A05 獨立重編。只複製快照，兩份候選封裝後逐一驗證及比較。"""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
from struct import unpack_from
import sys
from tempfile import TemporaryDirectory

import m20_native_support as support
from m20_tide import BASE, ROOT, COOKER, MAP_HEADER, MAP_INPUTS, check, files, read, sha, write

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
    profile = read(folder / "profile.json")
    previous = profile.get("previous")
    check(previous in support.RESEARCH_BASELINES, "unsupported research baseline")
    check(profile == {"profile": "breakwater", "previous": previous, "snapshot_sha256": expected},
          "expected locked native build profile")
    check(files(folder / "source") == read(snapshot), "source snapshot mismatch")
    check(not (folder / "python-input.json").exists(), "editor override")
    prior = read(ROOT / f"docs/game/M20_{previous.upper()}_INTEGRATION.json")
    check(sha(BASE / previous / "packages/index.json") ==
          prior["evidence_sha256"]["packages/index.json"], "prior index mismatch")


def prepare(first, second, expected):
    old = roots(first)[0]
    new, staging, output = roots(second)
    lock(old, expected)
    check(not any(p.exists() for p in (new, staging, output)), "Choose a fresh name")
    new.mkdir()
    for file in ("snapshot.json", "profile.json"):
        shutil.copyfile(old / file, new / file)
    snapshot = read(new / "snapshot.json")
    if MAP_HEADER in snapshot:
        check(set(MAP_INPUTS) <= snapshot.keys(), "incomplete map source")
        # Do not transfer the cooked header. Regenerate it from the pinned
        # recipe in the replica before the first CMake invocation.
        for name in snapshot:
            if name == MAP_HEADER:
                continue
            dest = new / "source" / name
            dest.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(old / "source" / name, dest)
        check(files(new / "source") == {k: v for k, v in snapshot.items() if k != MAP_HEADER},
              "changed map source")
        subprocess.run([sys.executable, "-I", "-B", COOKER, "--out", str(new / "map.json"),
                        "--header", MAP_HEADER], cwd=new / "source", check=True)
    else:
        shutil.copytree(old / "source", new / "source")
    lock(new, expected)
    check(not any((old / "source" / p).samefile(new / "source" / p)
                  for p in read(new / "snapshot.json")), "shared source files")
    print("verified", len(snapshot), "source files", expected)


def cooked_map(builds, native):
    """核對副本實際產出的地圖資料、原始六項引用及兩組 C++ 常數。"""
    snapshot = read(builds[1] / "snapshot.json")
    payload = builds[1] / "map.json"
    asset = read(payload)
    metadata = asset["metadata"]
    raw = {name: (builds[1] / "source" / name).read_bytes() for name in MAP_INPUTS if name != COOKER}
    check(all(sha256(data).hexdigest() == snapshot[name] for name, data in raw.items()), "island source lock")
    sources = {name.removeprefix("examples/"): sha256(data.replace(b"\r\n", b"\n")).hexdigest()
               for name, data in raw.items()}
    check(metadata["source_sha256"] == sources, "island data sources")
    content = payload.read_bytes()
    checksum = sha256(content).hexdigest()
    binaries = []
    for root, records in zip(builds, native):
        header = (root / "source" / MAP_HEADER).read_bytes()
        chunks = re.findall(rb'^R"B3D\((.*)\)B3D",$', header, re.MULTILINE)
        check(chunks and b"".join(chunks) == content, "island header payload")
        check(f'char digest[] = "{checksum}";'.encode() in header, "island content digest")
        embedded = {}
        for system in support.SYSTEMS:
            for role, folder, labels in (("editor", system, ("game", "island")),
                                         ("server", system + "-server", ("server", "client"))):
                for label in labels:
                    name = "b3d-" + label + support.suffix(system)
                    image = (root / folder / name).read_bytes()
                    check(sha256(image).hexdigest() == records[system + "-" + role]["linked_binaries"][name],
                          ("changed image", folder, name))
                    embedded[folder + "/" + name] = dict(content_digest_present=checksum.encode() in image,
                                                        chunks_present=sum(c in image for c in chunks))
        binaries.append(embedded)
    return dict(content_sha256=checksum, cooker_sha256=snapshot[COOKER], header_sha256=snapshot[MAP_HEADER],
                nodes=len(asset["nodes"]), road_length_m=metadata["road_length_m"], sources_lf_sha256=sources,
                sources_raw_sha256={name: snapshot[name] for name in raw}, chunk_count=len(chunks),
                binaries=binaries)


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
    build_args = commands["build"].copy()
    check(build_args.count("--parallel") == 1, "missing job count")
    position = build_args.index("--parallel") + 1
    parallel = int(build_args[position])
    check(1 <= parallel <= 8, "invalid job count")
    build_args[position] = "<jobs>"
    return dict(
        compiler_version=compiler,
        cmake_arguments_sha256=digest(commands),
        parallel=parallel,
        cmake_settings_sha256=digest({**commands, "build": build_args}),
        linked_binaries={p: sha(folder / p) for p in products},
        objects=len(objects),
        object_names_sha256=digest([p.replace(root.name, "<build>") for p in objects]),
        ninja_log_sha256=sha(log),
        cache_sha256=sha(cache),
        relocated_cache_sha256=sha256(text.replace(root.name, "<build>").encode()).hexdigest()
    )


def windows_image(path):
    """唯讀分析本機重編的 PE 映像，保留所有未辨識的差異。"""
    raw = path.read_bytes()
    pe, = unpack_from("<I", raw, 60)
    check(raw[pe:pe+4] == b"PE\0\0", "PE header")
    count, optional = unpack_from("<H12xH", raw, pe + 6)
    check(unpack_from("<H", raw, pe + 24)[0] == 0x20B, "expected PE32+")
    table = pe + 24 + optional
    debug_rva, debug_size = unpack_from("<II", raw, pe + 24 + 112 + 6 * 8)
    sections = {}
    debug = None
    for number in range(count):
        name, _, address, size, offset = unpack_from("<8s4I", raw, table + number * 40)
        sections[name.rstrip(b"\0").decode()] = raw[offset:offset+size]
        if address <= debug_rva < address + size:
            debug = offset + debug_rva - address
    check(".text" in sections, "missing executable section")
    # Only the COFF time/date, debug directory time/date, IMAGE_DEBUG_TYPE_REPRO
    # and the eight hex digits in an MSVC anonymous-namespace tag are masked.
    view = bytearray(raw)
    view[pe+8:pe+12] = bytes(4)
    if debug is not None:
        for start in range(debug, debug + debug_size, 28):
            view[start+4:start+8] = bytes(4)
            kind, size, _, payload = unpack_from("<IIII", raw, start + 12)
            if kind == 16:
                check(size <= 1024 and payload + size <= len(raw), "invalid REPRO record")
                view[payload:payload+size] = bytes(size)
    normalized = re.sub(rb"\?A0x[0-9a-fA-F]{8}(?=@)", b"?A0x00000000", view)
    return sections, bytes(view), normalized, path.parent.parent.name.encode("utf-16le") in raw


def windows_deltas(builds, native):
    details = {}
    for role in ("editor", "server", "install", "sdk"):
        folder = "windows" if role == "editor" else "windows-" + role
        for name in native[0]["windows-" + role]["linked_binaries"]:
            a, b = [windows_image(root / folder / name) for root in builds]
            details[name] = dict(
                different_sections=sorted(k for k in a[0].keys() | b[0].keys() if a[0].get(k) != b[0].get(k)),
                same_text=a[0][".text"] == b[0][".text"],
                same_without_repro_fields=a[1] == b[1],
                same_without_repro_and_anonymous_tags=a[2] == b[2],
                contains_build_directory_utf16=[a[3], b[3]],
            )
    return details


def verify_locked_build(name, expected):
    root, staging, output = roots(name)
    lock(root, expected)
    records = {system: support.verify_build(root, system) for system in support.SYSTEMS}
    support.check_inputs(root, staging)
    ref = rebuild.reference(output / "packages/index.json")
    index = ref["index"]
    receipt = dict(release_id=index["release_id"], platforms=records, snapshot_sha256=expected)
    members = {}
    for (product, platform), package in ref["packages"].items():
        manifest = package["manifest"]
        check(manifest["plan_id"] == index["plan_id"] and manifest["worlds"] == index["worlds"],
              "manifest lock mismatch")
        members[platform.removesuffix("-x64"), product] = {
            row["path"]: row["sha256"] for row in manifest["files"]
        }
    support.verify_files(records, members, read(root / "snapshot.json"),
                         networked=read(root / "profile.json")["previous"] in support.NETWORK_BASELINES)
    if read(root / "profile.json")["previous"] in support.PORTABLE_BASELINES:
        receipt["portable"] = dict(files=support.portable_files(root, output, members),
                                   missing_launcher="CAPABILITY_UNAVAILABLE")
    check(read(output / "rebuilt.json") == receipt, "native evidence mismatch")
    plan_id = index["plan_id"]
    plan = read(output / "workspace/.b3d/game" / sha256(b"main").hexdigest() / "release" / (plan_id + ".json"))
    check(plan.pop("plan_id") == plan_id == digest(plan) and plan["base_revision"] == index["base_revision"],
          "plan mismatch")
    check(all(Path(p).resolve() == staging / platform.removesuffix("-x64")
              for platform, p in plan["parameters"]["build_dirs"].items()), "staging lock")
    native = {f"{system}-{role}": native_evidence(root, system, role)
              for system in support.SYSTEMS for role in ("editor", "server", "install", "sdk")}
    return ref, plan, native


def relocated_lock(plan, native):
    """每份計畫只抽離工作區識別與建置位置。原始快取摘要必須能綁回當次建置。"""
    portable = {k: v for k, v in plan.items() if k not in ("workspace", "base_revision")}
    parameters = dict(plan["parameters"])
    parameters["build_dirs"] = {platform: platform.removesuffix("-x64")
                                 for platform in parameters["build_dirs"]}
    locks = []
    for row in plan["locks"]:
        system = row["platform"].removesuffix("-x64")
        # m20_refresh uses the platform editor build's cache for each of its
        # four products. Verify the full digest before substituting its copy.
        config = native[system + "-editor"]
        contents = dict(row["files"])
        check(contents["@CMakeCache.txt"] == config["cache_sha256"], "staging cache mismatch")
        contents["@CMakeCache.txt"] = config["relocated_cache_sha256"]
        locks.append(dict(row, files=contents))
    return digest(dict(portable, parameters=parameters, locks=locks))


def compare_one(key, packages, inputs, temp, controlled_records, worlds):
    product, platform = key
    pair = [ref["packages"][key] for ref in packages]
    row = rebuild.compare_packages(*pair, product)
    for label, source, package, content in zip(("A", "B"), inputs, pair, worlds, strict=True):
        staged = rebuild.stage(source, temp / label, key, package["guide"], content)
        check(not difference(staged, rebuild.payload(package, product)), "payload does not match staging")
    # Only vary the plan. Recompute build_id, notices and the manifest from B's own files.
    metadata = {name: value for name, value in pair[1]["manifest"].items()
                if name not in {"build_id", "files", "manifest_version", "external_distribution",
                                "product", "platform"}}
    metadata["plan_id"] = pair[0]["manifest"]["plan_id"]
    target = temp / pair[1]["record"]["filename"]
    controlled = archive.pack(temp / "B" / platform / product, target, product, platform, metadata)
    controlled_records[target.name] = dict(controlled, filename=target.name)
    row["artifact_ids"] = [p["record"]["artifact_id"] for p in pair]
    row["controlled_artifact_id"] = controlled["artifact_id"]
    row["same_with_first_plan"] = controlled["artifact_id"] == row["artifact_ids"][0]
    if not row["payload"] and metadata["worlds"] != pair[0]["manifest"]["worlds"]:
        # An embedded world's revision covers player and server files on *both*
        # platforms. Diagnose this propagation only when our payload is identical.
        metadata["worlds"] = pair[0]["manifest"]["worlds"]
        with_world = archive.pack(temp / "B" / platform / product, temp / "world" / target.name,
                                  product, platform, metadata)
        row["controlled_world_artifact_id"] = with_world["artifact_id"]
        row["same_with_first_plan_and_worlds"] = with_world["artifact_id"] == row["artifact_ids"][0]
    row["payload_count"] = [len(rebuild.payload(p, product)["files"]) for p in pair]
    row["component_counts"] = {component: sum(f["component"] == component for f in pair[0]["manifest"]["files"])
                               for component in sorted({f["component"] for f in pair[0]["manifest"]["files"]})}
    row["component_inventory"] = []
    for package in pair:
        notices = package["attachments"]["notices/components.json"]
        row["component_inventory"].append(dict(
            components=[{k: c[k] for k in ("name", "version", "license", "license_file", "license_sha256")}
                        for c in notices["components"]],
            rights_pending=notices["rights_pending"],
        ))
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
    refs, plans, native = zip(*(verify_locked_build(n, expected) for n in candidates))
    check(sha(builds[0] / "profile.json") == sha(builds[1] / "profile.json"), "profile mismatch")
    previous = read(builds[0] / "profile.json")["previous"]
    check(not any((builds[0] / "source" / p).samefile(builds[1] / "source" / p)
                  for p in read(builds[0] / "snapshot.json")), "shared source")
    keys = ("compiler_version", "cmake_settings_sha256", "objects", "object_names_sha256",
            "relocated_cache_sha256")
    differences = {name: [k for k in keys if native[0][name][k] != native[1][name][k]]
                   for name in native[0]}
    schedules = {name: [run[name]["parallel"] for run in native]
                 for name in native[0] if native[0][name]["parallel"] != native[1][name]["parallel"]}
    indices = [r["index"] for r in refs]
    # Each workspace holds its own M8 output. Never stage a world from an archive.
    worlds = [rebuild.content(index, release/"workspace/.b3d/game"/sha256(b"main").hexdigest()/"assets")
              for index, release in zip(indices, releases, strict=True)]
    report = dict(snapshot_sha256=expected, source_files=len(read(builds[0] / "snapshot.json")),
                  previous_index_sha256=sha(BASE / previous / "packages/index.json"),
                  release_ids=[i["release_id"] for i in indices], index_sha256=[r["sha256"] for r in refs],
                  plan_ids=[i["plan_id"] for i in indices],
                  relocated_input_lock_sha256=[relocated_lock(p, n) for p, n in zip(plans, native)],
                  plan_differences=[f["path"] for f in rebuild.fields(*plans)],
                  index_metadata=rebuild.metadata(*indices, "packages"),
                  native=native, native_differences=differences, scheduling_differences=schedules,
                  windows_deltas=windows_deltas(builds, native), packages={}, external_distribution=False)
    if MAP_HEADER in read(builds[0] / "snapshot.json"):
        report["cooked_map"] = cooked_map(builds, native)
    if previous in support.MULTIWORLD_BASELINES:
        from m20_causeway_worlds import portable_source, verify_worlds
        portable = portable_source(builds[0]/"source")
        check(previous not in support.PORTABLE_WORLD_BASELINES or portable,
              "new release lacks portable M8 input")
        # Verify in fresh scratch workspaces, leaving both native build roots intact.
        report["worlds"] = [verify_worlds(release/"packages/index.json", build/"source",
                                          work_root=BASE if portable else None)
                            for release, build in zip(releases, builds, strict=True)]
        check(all(read(path/"causeway-worlds.json") == info
                  for path, info in zip(releases, report["worlds"], strict=True)), "world evidence changed")
        if portable:
            first, second = report["worlds"]
            check(all(first[k] == second[k] for k in ("portable_sources", "gltf_sha256", "scene_sha256", "worlds")),
                  "portable M8 evidence differs across build directories")
        if previous in support.PORTABLE_WORLD_BASELINES:
            # Each run must independently switch against the actual pinned prior
            # release. Race winners may differ, but the allowed world delta cannot.
            from m20_channel_pair import check_history
            report["preview_histories"] = []
            for release, index in zip(releases, indices, strict=True):
                history = read(release/"channels.json")
                delta = read(release/"comparison.json")
                check_history(history, index, previous, delta)
                prior = history["adjacent"]["index"]
                check(digest(prior) == report["previous_index_sha256"], "unexpected preview predecessor")
                report["preview_histories"].append(dict(previous=prior["release_id"],
                    current=index["release_id"], channels_sha256=sha(release/"channels.json"),
                    comparison_sha256=sha(release/"comparison.json"),
                    generations=[event["generation"] for event in history["events"]],
                    unchanged_worlds=[k for k in index["worlds"] if index["worlds"][k] == prior["worlds"][k]]))
    else:
        check(not any(worlds), "unexpected external worlds")
    if previous in support.NETWORK_BASELINES:
        report["authority_fingerprints"] = [
            {system + suffix: support.authority_fingerprint(root / (system + suffix))
             for system in support.SYSTEMS for suffix in ("", "-server")}
            for root in builds
        ]
    controlled_records = {}
    with TemporaryDirectory(dir=BASE) as tmp:
        for key, package in refs[0]["packages"].items():
            name = package["record"]["filename"]
            row = compare_one(key, refs, inputs, Path(tmp), controlled_records, worlds)
            report["packages"][name] = row
            print(name, "payload differences", len(row["payload"]), "same plan", row["same_with_first_plan"])
    # Preserve B's package order and every other field. Never stage a synthetic
    # release. A matching digest requires every regenerated archive to agree.
    controlled_index = dict(indices[1])
    del controlled_index["release_id"]
    controlled_index.update(plan_id=indices[0]["plan_id"], base_revision=indices[0]["base_revision"],
                            packages=[controlled_records[r["filename"]] for r in indices[1]["packages"]])
    controlled_index["release_id"] = digest(controlled_index)
    report["controlled_index_sha256"] = digest(controlled_index)
    report["same_index_with_first_plan_and_revision"] = digest(controlled_index) == refs[0]["sha256"]
    rows = report["packages"].values()
    report.update(same_payload=all(not r["payload"] for r in rows),
                  same_archives=all(r["same_archive"] for r in rows),
                  same_with_first_plan=all(r["same_with_first_plan"] for r in rows),
                  same_index=refs[0]["sha256"] == refs[1]["sha256"])
    write(output, report)
    if "cooked_map" in report:
        island = report["cooked_map"]
        check(all(binary["content_digest_present"] and binary["chunks_present"] == island["chunk_count"]
                  for record in island["binaries"] for binary in record.values()),
              "missing embedded island data, see report")
    if "authority_fingerprints" in report:
        check(len({h for record in report["authority_fingerprints"] for h in record.values()}) == 1,
              "authority fingerprints differ, see report")
    check(not any(differences.values()), "build configuration differs, see report")
    check(len(set(report["relocated_input_lock_sha256"])) == 1, "input locks differ, see report")
    check(report["same_payload"] and report["same_with_first_plan"], "rebuild differences, see report")
    check(report["same_index_with_first_plan_and_revision"], "index differences, see report")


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
    try:
        main()
    except (RuntimeError, ValueError, OSError) as error:
        raise SystemExit(str(error)) from None
