"""本機研究來源套件。只核對及寫入資料，不載入套件內的程式碼。"""
import argparse
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import stat
import sys
import tarfile
import zipfile


FORMAT = "b3d.research.source.1"
PLATFORMS = ("windows-x64", "linux-x64")
ROOTS = {"src", "vendor", "plugins", "cmake", "linux", "assets", "physics", "play", "trial"}
# Older snapshots already include network/ but predate the stream source kit.
# Keep their authoring bundles byte-identical. Never infer a missing source
# from the working tree or admit an incomplete network module.
LIVE = {"game/network/live.cpp", "game/network/live.hpp"}
PLAYER_LINK = "game/network/player_link.hpp"
STREAM_NETWORK = LIVE | {"game/network/" + name for name in (
    "bench.hpp", "endpoint.hpp", "lanes.hpp", "module.cmake", "module.cpp", "module.hpp",
    "replication.cpp", "replication.hpp", "server.cpp", "simulation.cpp", "simulation.hpp",
    "streams.hpp", "tick_priority.hpp", "transport.cpp", "transport.hpp")}
NETWORK = STREAM_NETWORK | {PLAYER_LINK}
EXTRA = {"scripts/build_m6.ps1", "scripts/build_game.ps1", "tests/test_m10_graph.cpp",
         "game/CMakeLists.txt", "game/modules.cmake", "game/tests/memory_test.cpp"}
REQUIRED = EXTRA | {"game/src/memory.cpp", "game/src/memory.hpp", "game/linux/CMakeLists.txt",
                    "game/play/graph/lua/LICENSE.MIT", "game/vendor/nlohmann/LICENSE.MIT",
                    "game/trial/benchmark.cpp", "game/trial/query.hpp", "game/trial/memory_probe.cpp"}
RESEARCH_CLI = {"b3d/m19source.py", "b3d/m19linux.py", "b3d/m19compiler.py", "b3d/m19state.py"}
EXTENSIONS = {".c", ".cpp", ".h", ".hpp", ".inl", ".cmake", ".MIT", ".hlsl"}
MODULE_CLI = "b3d/m19_module_impact.py"
# Older snapshots already contain most of these directories. Keep the source
# set bound to the editor's capability, even when packaging historical releases.
MODULE_INPUTS = {
    "world": "coordinates.cpp environment.cpp environment.hpp generate.cpp generate.hpp stream.cpp stream.hpp",
    "npc": ("bench.cmake city.cpp city.hpp city_nav.hpp city_neighbors.hpp city_priority.hpp city_workers.hpp "
            "decision.cpp island.cpp island.hpp landing.cpp lod.cpp lod.hpp nav.cpp nav.hpp session.cpp "
            "steer.cpp steer.hpp"),
    "animation": "graphics.inl motion.cpp motion.hpp pose.cpp pose.hpp rag.cpp rag.hpp skin.cpp skin.hlsl skin.hpp",
    "lighting": ("calibration_gpu.hpp capture.cpp cluster.hlsl cluster.hpp image.hpp lit.inl material.cpp "
                 "material.hpp optical_core.hlsl optics.cpp optics.hpp optics_gpu.cpp optics_gpu.hlsl "
                 "pipeline.hpp rays.hpp shading.hpp shadow.cpp shadow.hpp shadow_gpu.hlsl"),
    "advanced": ("dxr.cpp dxr.hlsl pages.cpp pages.hpp reference.hpp snapshot.hpp temporal.cpp temporal.hpp "
                 "trace.cpp trace.hpp"),
    "effects": ("column.cpp common.hpp deform.cpp dock_presentation.cpp fender.cpp fender.hpp fracture.cpp "
                "liquid.cpp visual.cpp volume.cpp"),
}
RENDER = {"game/render/" + name for name in (
    "api.hpp", "dispatch.cpp", "graph7.hpp", "shader.hpp", "scene.cpp", "scene.hpp",
    "island.inl", "assets_scene.cpp", "preview_lights.hpp")}
EXPANDED = RENDER | {"game/physics/rotation.hpp"} | {
    f"game/{module}/{name}" for module, names in MODULE_INPUTS.items()
    for name in ("module.cmake", "module.cpp", "module.hpp", *names.split())}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return sha256(data).hexdigest()


def pinned(path, expected):
    data = path.read_bytes()
    require(digest(data) == expected.lower(), f"SHA256_MISMATCH {path.name}")
    return data


def allowed(name):
    parts = name.split("/")
    return name in NETWORK or name in EXPANDED or name in EXTRA or (
        len(parts) >= 3 and parts[0] == "game" and parts[1] in ROOTS and
        (parts[-1] == "CMakeLists.txt" or Path(name).suffix in EXTENSIONS))


# The standalone M20 editor verifier ships without b3d. Keep these device
# names aligned with m20_archive.valid_component (test_m20_paths).
_DEVICES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    prefix + digit for prefix in ("COM", "LPT") for digit in "123456789\u00b9\u00b2\u00b3"
}


def validate(name, seen):
    parts = name.split("/")
    require(all(p and p not in (".", "..") and not p.endswith((" ", "."))
                and p.partition(".")[0].rstrip(" ").upper() not in _DEVICES and not any(
                    ord(c) < 32 or c in '\\:*?"<>|' for c in p) for p in parts), f"INVALID_PATH {name}")
    require(name.casefold() not in seen, f"DUPLICATE_PATH {name}")
    seen.add(name.casefold())


def archive(data, is_tar=False):
    # 先確認外部摘要，再只取一般檔案的內容。忽略封存內的擁有者和權限。
    files, seen = {}, set()
    if is_tar:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as reader:
            for member in reader:
                validate(member.name, seen)
                require(member.isfile(), f"INVALID_MEMBER {member.name}")
                files[member.name] = reader.extractfile(member).read()
    else:
        with zipfile.ZipFile(io.BytesIO(data)) as reader:
            for member in reader.infolist():
                validate(member.filename, seen)
                require(stat.S_IFMT(member.external_attr >> 16) in (0, stat.S_IFREG),
                        f"INVALID_MEMBER {member.filename}")
                files[member.filename] = reader.read(member)
    return files


def read_editor(index, release, platform):
    item, = [row for row in release["packages"] if row["product"] == "editor" and row["platform"] == platform]
    suffix = ".zip" if platform == "windows-x64" else ".tar.gz"
    require(item["filename"] == f"b3d-editor-{platform}{suffix}", "EDITOR_NAME_MISMATCH")
    data = pinned(index.parent / item["filename"], item["artifact_id"])
    files = archive(data, suffix == ".tar.gz")
    body = files["manifest.json"]
    require(digest(body) == item["manifest_digest"], "EDITOR_MANIFEST_MISMATCH")
    manifest = json.loads(body)
    require(all(item[k] == manifest[k] for k in ("product", "platform", "build_id"))
            and release["plan_id"] == manifest["plan_id"], "EDITOR_VERSION_MISMATCH")
    modes = {"manifest.json": 0o644}
    for row in manifest["files"]:
        key = row["path"]
        require(key not in modes and digest(files[key]) == row["sha256"] and row["mode"] in (0o644, 0o755),
                f"EDITOR_CONTENT_MISMATCH {key}")
        modes[key] = row["mode"]
    require(files.keys() == modes.keys(), "UNDECLARED_EDITOR_FILES")
    require(RESEARCH_CLI <= files.keys(), "MISSING_RESEARCH_CLI")
    return files, modes, item["artifact_id"]


def check_network(files):
    # Both old and new snapshots contain network/module.cpp. Look at the
    # verified source bytes, never execute an editor or infer the version
    # from the presence of the header that may itself be missing.
    linked = any(b'"player_link.hpp"' in files[name] for name in STREAM_NETWORK)
    require(not linked or PLAYER_LINK in files, "MISSING_NETWORK_INPUTS")
    require(linked or PLAYER_LINK not in files, "NETWORK_VERSION_MISMATCH")


def sources(root, snapshot):
    files, seen = {}, set()
    expanded = MODULE_CLI in snapshot
    if expanded:
        require(EXPANDED <= snapshot.keys(), "MISSING_MODULE_INPUTS")
    live = expanded or PLAYER_LINK in snapshot or bool(LIVE.intersection(snapshot))
    if live:
        require(STREAM_NETWORK <= snapshot.keys(), "MISSING_NETWORK_INPUTS")
    for key in sorted(snapshot):
        if key in EXPANDED and not expanded:
            continue
        if key in NETWORK and not live:
            continue
        if allowed(key):
            validate(key, seen)
            path = root / key
            require(path.resolve() == path, f"SOURCE_ALIAS {key}")
            files[key] = pinned(path, snapshot[key])
    if live:
        check_network(files)
    require(REQUIRED <= files.keys(), f"MISSING_INPUTS {sorted(REQUIRED - files.keys())}")
    return files


def compatible(build, snap_hash, snapshot, platform, files):
    require((MODULE_CLI in files) == (MODULE_CLI in snapshot), "MODULE_EDITOR_MISMATCH")
    record = json.loads((build / platform.split("-")[0] / "compiled.json").read_bytes())
    require(record["snapshot_sha256"] == snap_hash, "NATIVE_SNAPSHOT_MISMATCH")
    for key, data in files.items():
        if key.startswith(("b3d/", "game/")):
            require(digest(data) == snapshot.get(key), f"EDITOR_SNAPSHOT_MISMATCH {key}")
    windows = platform == "windows-x64"
    bindings = {"b3d-game": ".runtime/game/build/b3d-game.exe",
                "b3d-island": ".runtime/game/build/b3d-island" + (".exe" if windows else "")}
    if windows:
        bindings["b3d-editor"] = "b3d-editor.exe"
    for key, packaged in bindings.items():
        native = key + (".exe" if windows else "")
        require(record["binaries"][native] == digest(files[packaged]),
                f"NATIVE_EDITOR_MISMATCH {key}")


def pack(args):
    build = args.snapshot.resolve().parent
    raw = pinned(args.snapshot, args.snapshot_sha256)
    snapshot = json.loads(raw)
    source = sources(build / "source", snapshot)
    release = json.loads(pinned(args.index, args.index_sha256))
    editors = {}
    for platform in PLATFORMS:
        files, _, editors[platform] = read_editor(args.index, release, platform)
        compatible(build, digest(raw), snapshot, platform, files)
    info = dict(format=FORMAT, release_id=release["release_id"], index_sha256=args.index_sha256.lower(),
                snapshot_sha256=digest(raw), editors=editors, external_distribution=False,
                files={name: digest(data) for name, data in source.items()})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as bundle:
        bundle.writestr(zipfile.ZipInfo("source.json"), json.dumps(info, sort_keys=True).encode())
        for name, data in sorted(source.items()):
            bundle.writestr(zipfile.ZipInfo("source/" + name), data, zipfile.ZIP_DEFLATED)
    with args.output.open("xb") as stream:
        stream.write(buf.getvalue())
    return dict(release_id=info["release_id"], snapshot_sha256=info["snapshot_sha256"],
                bundle_sha256=digest(buf.getvalue()), index_sha256=info["index_sha256"],
                tool_sha256=digest(Path(__file__).read_bytes()), sources=len(source), editors=editors)


def read_bundle(args):
    bundle = archive(pinned(args.bundle, args.bundle_sha256))
    info = json.loads(bundle.pop("source.json"))
    require(info["format"] == FORMAT and info["external_distribution"] is False, "SOURCE_VERSION_MISMATCH")
    return info, bundle


def verified_sources(info, bundle, editor=None):
    require(REQUIRED <= info["files"].keys() and len(bundle) == len(info["files"]), "SOURCE_SET_MISMATCH")
    expanded = bool(EXPANDED.intersection(info["files"]))
    if editor is not None and MODULE_CLI not in editor:
        require(not expanded, "MODULE_EDITOR_MISMATCH")
    if expanded or (editor is not None and MODULE_CLI in editor):
        require(EXPANDED <= info["files"].keys(), "MISSING_MODULE_INPUTS")
    live = expanded or bool(NETWORK.intersection(info["files"]))
    if live:
        require(STREAM_NETWORK <= info["files"].keys(), "MISSING_NETWORK_INPUTS")
    seen = {key.casefold() for key in editor or ()}
    files = {}
    for key, expected in info["files"].items():
        validate(key, seen)
        require(allowed(key), f"FORBIDDEN_SOURCE {key}")
        data = bundle["source/" + key]
        require(digest(data) == expected, f"SOURCE_CONTENT_MISMATCH {key}")
        files[key] = data
    if live:
        check_network(files)
    return files


def assemble(args):
    dest = args.destination.absolute()
    require(not os.path.lexists(dest), "DESTINATION_EXISTS")
    require(dest.parent.is_dir() and dest.parent.resolve() == dest.parent, "DESTINATION_PARENT_REQUIRED")
    release = json.loads(pinned(args.index, args.index_sha256))
    info, bundle = read_bundle(args)
    require(info["index_sha256"] == args.index_sha256.lower()
            and info["release_id"] == release["release_id"], "SOURCE_VERSION_MISMATCH")
    files, modes, editor_hash = read_editor(args.index, release, args.platform)
    require(info["editors"][args.platform] == editor_hash, "SOURCE_EDITOR_MISMATCH")
    for key, data in verified_sources(info, bundle, files).items():
        files[key], modes[key] = data, 0o644
    # mkdir 是原子且排他的。寫入途中失敗時不接管或清理既有目錄。
    dest.mkdir()
    for key, data in files.items():
        path = dest / key
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(data)
        if os.name == "posix":
            path.chmod(modes[key])
    return dict(release_id=info["release_id"], platform=args.platform, editor_sha256=editor_hash,
                snapshot_sha256=info["snapshot_sha256"], sources=len(info["files"]),
                location=str(dest), compiled=False, external_distribution=False)


def capabilities(args):
    # Preserve legacy modules (special hosts and the default build). Trial
    # is a benchmark, separate from the ten native gameplay modules.
    native = ["assets", "physics", "play", "lighting", "world", "animation", "npc", "network",
              "advanced", "effects"]
    optional = [dict(name="network", requires=sorted(LIVE))]
    for module in MODULE_INPUTS:
        optional.append(dict(name=module, requires=[f"game/{module}/module.cmake"],
                             requires_editor=[MODULE_CLI], group="expanded"))
    result = dict(format=FORMAT, operations=["pack", "assemble"], platforms=PLATFORMS,
                  trusted_inputs=["index", "snapshot (pack)", "bundle (assemble)"],
                  modules=["memory", "trial", "core", ["assets", "physics", "play", "trial"]],
                  native_modules=native, optional_modules=optional,
                  expanded=dict(modules=list(MODULE_INPUTS), requires_network=True, all_or_none=True),
                  conditional_headers=[dict(path=PLAYER_LINK, module="network", editable=False)],
                  bundle_inspection=["--bundle", "--bundle-sha256"],
                  executes_code=False, external_distribution=False)
    require((args.bundle is None) == (args.bundle_sha256 is None), "BUNDLE_AND_DIGEST_REQUIRED")
    if args.bundle is not None:
        info, bundle = read_bundle(args)
        files = verified_sources(info, bundle)
        result["bundle"] = dict(release_id=info["release_id"], sources=len(files),
                                native_modules=[m for m in native if f"game/{m}/module.cmake" in files],
                                player_link_header=PLAYER_LINK in files,
                                editor_verified=False, compiled=False)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    inspect = commands.add_parser("capabilities")
    inspect.add_argument("--bundle", type=Path)
    inspect.add_argument("--bundle-sha256")
    for action in ("pack", "assemble"):
        p = commands.add_parser(action)
        p.add_argument("--index", type=Path, required=True)
        p.add_argument("--index-sha256", required=True)
        name = "snapshot" if action == "pack" else "bundle"
        p.add_argument(f"--{name}", type=Path, required=True)
        p.add_argument(f"--{name}-sha256", required=True)
        p.add_argument("--output" if action == "pack" else "--destination", type=Path, required=True)
        if action == "assemble":
            p.add_argument("--platform", choices=PLATFORMS, required=True)
    args = parser.parse_args()
    if args.action == "capabilities":
        return capabilities(args)
    return pack(args) if args.action == "pack" else assemble(args)


if __name__ == "__main__":
    try:
        print(json.dumps(dict(success=True, result=main())))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, EOFError,
            tarfile.TarError, zipfile.BadZipFile) as exc:
        print(json.dumps(dict(success=False, error=str(exc))))
        sys.exit(1)
