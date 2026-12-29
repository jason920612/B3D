"""在已有 MSVC 環境的工作樹及 WSL 分別建置、封裝及驗收本機候選。"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import time_ns

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
BASE = ROOT / ".runtime/m20"
WINDOWS = os.name == "nt"
SYSTEM = "windows" if WINDOWS else "linux"
PLATFORM = SYSTEM + "-x64"
SUFFIX = ".exe" if WINDOWS else ""

PYTHON = [sys.executable, "-X", "utf8", "-B"]
SDK_DOCS = ("docs/game/M20_SDK.md", "docs/game/MODULES.md")
BUILTIN_PRIORS = {"breakwater":"tide", "foundry":"breakwater", "harborlight":"foundry",
                  "seawall":"harborlight", "headland":"seawall", "causeway":"headland",
                  "estuary":"causeway", "inlet":"estuary"}
COOKER = "scripts/build_m10_island.py"
MAP_HEADER = "game/play/island_cooked.hpp"
MAP_INPUTS = (COOKER, "examples/start/island.json", "examples/start/lighthouse.json",
              "examples/city/world.json", "examples/city/lock.json",
              "examples/tools/road/workflow.json", "examples/tools/road/manifest.json")


def check(ok, label):
    if not ok:
        raise RuntimeError(str(label))


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def write(target, obj):
    with target.open("x", encoding="utf8", newline="\n") as f:
        json.dump(obj, f, indent=2)
        f.write("\n")


def read(target):
    return json.loads(target.read_bytes())


def run(name, args):
    argv = list(map(str, args))
    RECORDS.mkdir(exist_ok=True, parents=True)
    tick = time_ns()
    log = RECORDS / f"{SYSTEM}-{name}-{tick}"
    print(log.name, argv, flush=True)
    with log.with_suffix(".log").open("xb") as stdout, log.with_suffix(".err").open("xb") as stderr:
        rc = subprocess.run(argv, stdout=stdout, stderr=stderr, cwd=ROOT,
                            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"}).returncode
    write(log.with_suffix(".json"), dict(argv=argv, returncode=rc, duration_s=(time_ns()-tick)/1e9))
    check(rc == 0, (log, rc))
    return log.with_suffix(".log")


def tool(name, *args):
    return run(name, [*PYTHON, SCRIPTS / (name + ".py"), *args])


def files(path):
    return {p.relative_to(path).as_posix(): sha(p) for p in sorted(path.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts}


def capture_island(root, source):
    # Older previews predate the cooker. A partial new checkout must fail closed.
    if (not (root / MAP_HEADER).exists() and not (root / "examples/start/island.json").exists()
            and b"island_cooked.hpp" not in (source / "game/play/island.cpp").read_bytes()):
        return
    check((source / MAP_HEADER).is_file(), "missing cooked island")
    for name in MAP_INPUTS:
        (source / name).parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(root / name, source / name)
    subprocess.run([*PYTHON, "-I", source / COOKER, "--check"], cwd=source, check=True)


def capture():
    check(WINDOWS, "capture on Windows")
    check(not any(p.exists() for p in (BUILD, INPUT, OUT)), "choose a fresh candidate name")
    if args.previous in RESEARCH_BASELINES:
        import m20_native_support as support
        missing = [p for p in support.RESEARCH_REQUIRED if not (ROOT/p).is_file()]
        check(not missing, ("missing research inputs", missing))
        prior = read(ROOT/f"docs/game/M20_{args.previous.upper()}_INTEGRATION.json")
        check(sha(args.previous_index) == prior["evidence_sha256"]["packages/index.json"], "prior index")
    SOURCE.mkdir(parents=True)
    for folder in ("game", "b3d"):
        shutil.copytree(ROOT / folder, SOURCE / folder, ignore=shutil.ignore_patterns("__pycache__"))
    if args.profile == "breakwater":
        import m20_native_support as support
        extras = support.RESEARCH_INPUTS if args.previous in RESEARCH_BASELINES else ()
        if args.previous in support.MULTIWORLD_BASELINES:
            from m20_causeway_worlds import INPUTS
            extras = (*extras, *INPUTS)
        for name in (*SDK_DOCS, *extras):
            (SOURCE / name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(ROOT / name, SOURCE / name)
    capture_island(ROOT, SOURCE)
    baseline = files(SOURCE)
    check(all(sha(ROOT/name) == digest for name, digest in baseline.items()), "source changed during copy")
    write(BUILD / "snapshot.json", baseline)
    lock = {"profile":args.profile, "snapshot_sha256":sha(BUILD/"snapshot.json")}
    if args.previous in RESEARCH_BASELINES:
        lock["previous"] = args.previous
    write(BUILD / "profile.json", lock)
    print("snapshot", len(baseline))


def validate():
    snapshot = read(BUILD / "snapshot.json")
    current = files(SOURCE)
    check(snapshot == current, "isolated snapshot mismatch")
    if (BUILD/"python-input.json").is_file():
        check(args.previous not in RESEARCH_BASELINES, "research requires a single snapshot")
        revised = read(BUILD/"python-input.json")
        check(files(BUILD/"python-input") == revised, "revised editor inputs changed")
        current = {k:v for k,v in current.items() if not k.startswith("b3d/")}
        current.update({"b3d/"+k:v for k,v in revised.items()})
        snapshot = current
    changed = [name for name, h in snapshot.items() if not (ROOT/name).is_file() or sha(ROOT/name)!=h]
    check(not changed, ("worktree changed", changed[:10]))
    check(files(ROOT/"b3d") == {n[4:]:v for n,v in snapshot.items() if n.startswith("b3d/")}, "new Python files")
    check(files(ROOT/"game") == files(SOURCE/"game"), "new native files")


def capture_editor():
    check(args.previous not in RESEARCH_BASELINES, "research requires a single snapshot")
    check(WINDOWS and not INPUT.exists() and not OUT.exists(), "before packaging only")
    check(read(BUILD/"snapshot.json") == files(SOURCE), "changed source snapshot")
    check(files(ROOT/"game") == files(SOURCE/"game"), "native source changed")
    before, after = files(SOURCE/"b3d"), files(ROOT/"b3d")
    changed = sorted(n for n in before.keys() | after.keys() if before.get(n) != after.get(n))
    check(changed and changed == sorted(args.accept_editor or []), ("review files", changed))
    shutil.copytree(ROOT/"b3d", BUILD/"python-input", ignore=shutil.ignore_patterns("__pycache__"))
    check(files(BUILD/"python-input") == after, "editor changed during capture")
    write(BUILD/"python-input.json", after)
    write(BUILD/"python-revision.json", {n:[before.get(n),after.get(n)] for n in changed})
    validate()

def build(kind, jobs):
    server = kind == "server"
    builddir = SERVER if server else EDITOR
    check(not OUT.exists() and not INPUT.exists(), "candidate already staged")
    check(read(BUILD / "snapshot.json") == files(SOURCE), "source snapshot mismatch")
    if builddir.exists():
        cache = builddir/"CMakeCache.txt"
        check(cache.is_file() and not (builddir/"origin.json").exists(), "not a previous isolated CMake directory")
    src = SOURCE / "game"
    if not WINDOWS:
        src /= "linux"
    compiler = shutil.which("cl") if WINDOWS else "clang++"
    check(compiler, "run build_m6.ps1 -EnvironmentOnly")
    flags = [f"-DCMAKE_CXX_COMPILER={compiler}", "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_TESTING=OFF"]
    if WINDOWS:
        flags += ["-DB3D_PORTABLE_RELEASE=ON"]
    if server:
        flags += ["-DB3D_SERVER_ONLY=ON"]
        targets = ["b3d-server", "b3d-client"]
    else:
        flags += ["-DB3D_MODULES=ON"]
        targets = ["b3d-game", "b3d-island", "b3d_counter_v1", "b3d_counter_v2"]
        if WINDOWS:
            flags += ["-DB3D_MODULE_LIST=all", "-DB3D_RENDER=ON", "-DB3D_ADVANCED_DXR=ON"]
            targets.append("b3d-editor")
        else:
            modules = "assets,physics,play,npc,lighting,trial"
            if args.profile == "breakwater":
                modules += ",animation,effects"
            if args.previous in PORTABLE_BASELINES:
                modules += ",advanced"
            if args.previous in NETWORK_BASELINES:
                modules += ",network,world"
            flags += [f"-DB3D_MODULE_LIST={modules}", "-DB3D_PLAYER_VULKAN=ON",
                      f"-DB3D_SDL_PREFIX={args.sdl_prefix}"]
    run(kind+"-configure", ["cmake", "-S", src, "-B", builddir, "-G", "Ninja", *flags])
    run(kind+"-build", ["cmake", "--build", builddir, "--parallel", jobs, "--target", *targets])
    if args.profile == "breakwater":
        import m20_native_support as support
        names = (["b3d-client", "b3d-server"] if server else ["b3d-game","b3d-island"])
        if not server and WINDOWS:
            names.append("b3d-editor")
        write(builddir/"compiled.json", {
            "snapshot_sha256": sha(BUILD/"snapshot.json"), "cache_sha256":sha(builddir/"CMakeCache.txt"),
            "modules": (builddir/"b3d-modules.txt").read_text().splitlines(),
            "binaries": {name+SUFFIX:sha(builddir/(name+SUFFIX)) for name in names},
            "shaders": files(builddir/"shaders") if not server else {},
            "embedded_shaders": support.embedded_shaders(builddir, SYSTEM) if not server else {},
        })


def adopt():
    check(args.profile == "tide", "Breakwater requires a new server build")
    check(WINDOWS and not SERVER.exists(), "adopt only once on Windows")
    native = args.server_source.resolve()
    current, prior = files(SOURCE/"game"), files(native/"game")
    scope = {"src", "vendor", "plugins", "physics", "world", "npc", "play", "animation",
             "effects", "advanced", "network", "assets"}
    names = [n for n in current.keys() | prior.keys() if n.split("/")[0] in scope and
             n.endswith((".cpp", ".c", ".hpp", ".h", ".inl", ".cmake"))]
    mismatches = [n for n in names if current.get(n) != prior.get(n)]
    check(not mismatches, ("rebuild required", mismatches))
    before = native/"build"
    cache = (before/"CMakeCache.txt").read_text(encoding="utf8")
    check("B3D_SERVER_ONLY:BOOL=ON" in cache and "CMAKE_BUILD_TYPE:STRING=Release" in cache, "server flags")
    SERVER.mkdir()
    for name in ("b3d-server.exe", "b3d-client.exe", "CMakeCache.txt", "compile_commands.json"):
        shutil.copyfile(before / name, SERVER / name)
    write(SERVER/"origin.json", dict(path=str(before), inputs=len(names), outputs=files(SERVER)))


def network():
    check(not OUT.exists() and not INPUT.exists(), "candidate already staged")
    check(not (BUILD / (SYSTEM + "-network.json")).exists(), "already verified")
    proof = tool("check_m20_headless", SERVER, "--handshake", SERVER/"handshake.json", "--city")
    output = read(proof)
    check(output["server_sha256"] == sha(SERVER/("b3d-server"+SUFFIX)), "server")
    check(output["client_sha256"] == sha(SERVER/("b3d-client"+SUFFIX)), "client")
    write(BUILD / (SYSTEM + "-network.json"), output)


def pack():
    check(WINDOWS and not OUT.exists(), "new candidate only")
    validate()
    if args.previous in PORTABLE_WORLD_BASELINES:
        from m20_causeway_worlds import portable_source
        check(portable_source(SOURCE), "Causeway successors require portable M8 sources")
    gate = BUILD/"seawall.json"
    if args.name in ("seawall","headland","causeway") or args.previous in PORTABLE_WORLD_BASELINES or gate.exists():
        import m20_seawall
        check(read(gate) == m20_seawall.verify(BUILD), "Seawall preflight changed")
    for key in ("windows", "linux"):
        server = BUILD / (key+"-server")
        ext = ".exe" if key == "windows" else ""
        report = read(BUILD / (key + "-network.json"))
        for item in ("server", "client"):
            check(report[item+"_sha256"] == sha(server/("b3d-"+item+ext)), "network changed")
        check(report["handshake"] == read(server/"handshake.json"), "handshake changed")
        enabled = (BUILD/key/"b3d-modules.txt").read_text().splitlines()
        check({"trial", "play", "npc"}.issubset(enabled), "editor modules")
    check(not INPUT.exists(), "choose a fresh staging directory")
    previous, extra = PREV, []
    if args.profile == "breakwater":
        import m20_native_support as support
        previous, extra = support.stage(BUILD, PREV, args.previous_index, ROOT)
        if args.previous in NETWORK_BASELINES:
            extra.append("--editor-network")
    tool("m20_refresh", "--windows", BUILD/"windows", "--linux", BUILD/"linux",
         "--windows-network", BUILD/"windows-server", "--linux-network", BUILD/"linux-server",
         "--previous", previous, "--output", INPUT, *extra,
         *(["--editor-source", SOURCE] if args.previous in RESEARCH_BASELINES else []))
    validate()
    if args.profile == "breakwater":
        support.check_inputs(BUILD, INPUT)
    worlds = ["--causeway-source", SOURCE] if args.previous in MULTIWORLD_BASELINES else []
    if args.previous in PORTABLE_WORLD_BASELINES:
        worlds.extend(["--previous-index", args.previous_index])
    tool("m20_candidate", OUT, "--windows-x64", INPUT/"windows", "--linux-x64", INPUT/"linux",
         "--channels", *worlds)
    if worlds:
        validate()
    index = OUT/"packages/index.json"
    data = read(index)
    check(data["external_distribution"] is False and len(data["packages"]) == 8, "candidate")
    if worlds:
        from m20_causeway_worlds import portable_source, verify_worlds
        # Independently reconstruct in the build tree, away from the packaging scratch path.
        parent = BUILD if portable_source(SOURCE) else None
        write(OUT/"causeway-worlds.json", verify_worlds(index, SOURCE, work_root=parent))
    if args.profile == "breakwater":
        support.verify_package(BUILD, OUT, data)
    if gate.exists():
        check(data["compatibility"] == read(gate)["platforms"]["windows"]["compatibility"],
              "preflight compatibility mismatch")
        write(OUT/"seawall.json", read(gate))
    tool("m20_compare", args.previous_index.resolve(), index, "--output", OUT/"comparison.json")
    for name, row in read(OUT/"comparison.json")["packages"].items():
        changes = [entry["path"] for entry in row["product_changes"]]
        check(not any(p.startswith("python/") for p in changes), "runtime delta")
        if args.profile == "tide":
            check(not any(p.startswith("b3d-install") for p in changes), "installer delta")
        if args.profile == "tide" and "b3d-sdk-" in name:
            check(not changes, "SDK delta")
    print("candidate", data["release_id"], sha(index))


def probe(step):
    app = OUT/"離線 測試"/PLATFORM
    editor = app/"editor"
    index = OUT/"packages/index.json"
    rid = read(index)["release_id"]
    if step in ("probe", "basic"):
        tool("m20_probe", OUT)
    if step in ("probe", "headless"):
        proof = read(tool("check_m20_headless", app, "--city"))
        check(proof["handshake"] == read(index)["compatibility"]["network"], "packaged handshake")
        write(OUT/"evidence"/("headless-"+SYSTEM+".json"), proof)
    if step in ("probe", "trial"):
        python = editor/"python/python.exe" if WINDOWS else sys.executable
        run("trial", [python, "-I", "-B", SCRIPTS/"m20_editor_trial.py", editor, OUT/("trial-"+SYSTEM)])
    if step == "stream" or (step == "probe" and args.previous in NETWORK_BASELINES):
        check(args.previous in NETWORK_BASELINES, "editor stream requires a network-enabled candidate")
        python = editor/"python/python.exe" if WINDOWS else sys.executable
        run("stream", [python, "-I", "-B", SCRIPTS/"m20_editor_stream.py", editor,
                       app/"server"/("b3d-server"+SUFFIX), OUT/"evidence"/("editor-stream-"+SYSTEM+".json")])
    if step in ("probe", "sdk"):
        tool("m20_sdk", index, OUT/("sdk-"+SYSTEM), "--release-id", rid)


if __name__ == "__main__":
    from m20_native_support import (RESEARCH_BASELINES, PORTABLE_BASELINES, NETWORK_BASELINES,
                                    MULTIWORLD_BASELINES, PORTABLE_WORLD_BASELINES)
    parser = argparse.ArgumentParser()
    commands = dict(capture=capture, capture_editor=capture_editor, validate=validate, adopt=adopt, network=network, pack=pack,
                    cross=lambda:tool("cross_m15", "--windows", OUT/"離線 測試/windows-x64",
                                     "--linux", OUT/"離線 測試/linux-x64",
                                     "--out", OUT/"evidence/headless-cross.json"),
                    archive=lambda:tool("m20_archive_check", "--index", OUT/"packages/index.json",
                                        "--output", OUT/"archive-check"),
                    dxr=lambda:tool("m16_player_shadow", OUT/"離線 測試/windows-x64/player/b3d-player.exe",
                                    OUT/"sun-dxr"))
    parser.add_argument("action", choices=[*commands, "editor", "server", "support", "probe", "basic", "headless", "trial", "sdk", "stream"])
    parser.add_argument("--jobs", type=int, choices=range(1, 9), default=2)
    parser.add_argument("--name", default="tide", help="新建於 .runtime/m20 的本機候選名稱")
    parser.add_argument("--profile", choices=("tide","breakwater"), help="capture 時選定，後續自動沿用")
    parser.add_argument("--previous", choices=("tide", *RESEARCH_BASELINES), help="全套重編採用的前版")
    parser.add_argument("--previous-index", type=Path)
    parser.add_argument("--previous-input", type=Path)
    parser.add_argument("--server-source", type=Path, default=ROOT/".runtime/m15/dispatch",
                        help="adopt 用的獨立工作區，需包含 game 和 build")
    parser.add_argument("--sdl-prefix", default="/tmp/b3d-sdl/usr")
    parser.add_argument("--accept-editor", nargs="+", help="封裝前另鎖已檢視的 b3d 子目錄檔案名稱")
    args = parser.parse_args()
    if not args.name.isascii() or not args.name.isalnum():
        parser.error("Use an alphanumeric name")
    OUT = BASE / args.name
    BUILD = BASE / (args.name+"-build")
    SOURCE = BUILD / "source"
    INPUT = BASE / (args.name+"-input")
    EDITOR = BUILD / SYSTEM
    SERVER = BUILD / (SYSTEM+"-server")
    if (BUILD/"profile.json").is_file():
        locked = read(BUILD/"profile.json")
        check(locked["snapshot_sha256"] == sha(BUILD/"snapshot.json"), "snapshot lock changed")
        check(args.profile in (None, locked["profile"]), "profile mismatch")
        args.profile = locked["profile"]
        if args.profile == "breakwater":
            prior = locked.get("previous", "tide")
            check(args.previous in (None, prior), "prior release mismatch")
            args.previous = prior
    if args.profile is None:
        args.profile = "breakwater" if args.name in BUILTIN_PRIORS else "tide"
    if args.profile == "tide":
        check(args.previous is None, "Tide builds use Beacon")
        args.previous = "beacon"
    elif args.previous is None:
        args.previous = BUILTIN_PRIORS.get(args.name, "tide")
    if args.name in BUILTIN_PRIORS:
        check(args.previous == BUILTIN_PRIORS[args.name], "incorrect candidate baseline")
    if args.previous_index is None:
        args.previous_index = BASE/args.previous/"packages/index.json"
    prior_input = "pkg-beacon" if args.profile == "tide" else args.previous+"-input"
    PREV = (args.previous_input or BASE/prior_input).resolve()
    RECORDS = BUILD / "logs"
    if args.action in commands:
        commands[args.action]()
    elif args.action == "support":
        import m20_native_support as support
        check(args.profile == "breakwater" and not INPUT.exists() and not OUT.exists(), "fresh Breakwater build only")
        validate()
        if (BUILD/(SYSTEM+"-support.json")).is_file():
            # 並行組已完成 SDK 與安裝器。連同兩個原生組一併重驗，避免覆寫。
            verified = support.verify_build(BUILD, SYSTEM)
            print("verified existing support", SYSTEM, verified["support"]["installer_sha256"])
        else:
            support.build(BUILD, SYSTEM, args.jobs, run)
    elif args.action in ("editor", "server"):
        build(args.action, args.jobs)
    else:
        probe(args.action)
