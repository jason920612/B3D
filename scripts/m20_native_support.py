"""Breakwater 封裝使用的獨立安裝器、SDK 建置與比對。"""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

SYSTEMS = ("windows", "linux")
PORTABLE_WORLD_BASELINES = ("causeway", "estuary")
MULTIWORLD_BASELINES = ("headland", *PORTABLE_WORLD_BASELINES)
NETWORK_BASELINES = ("seawall", *MULTIWORLD_BASELINES)
PREFLIGHT_BASELINES = ("harborlight", *NETWORK_BASELINES)
PORTABLE_BASELINES = ("foundry", "harborlight", *NETWORK_BASELINES)
RESEARCH_BASELINES = ("breakwater", *PORTABLE_BASELINES)
RESEARCH_INPUTS = ("scripts/build_m6.ps1", "scripts/build_game.ps1", "tests/test_m10_graph.cpp")
RESEARCH_REQUIRED = (*RESEARCH_INPUTS, "game/tests/memory_test.cpp", "game/trial/memory_probe.cpp",
                     "b3d/m19linux.py", "game/play/graph/lua/LICENSE.MIT", "game/vendor/nlohmann/LICENSE.MIT")
SOURCE_FILES = {
    "docs/LICENSE.MIT": "game/vendor/nlohmann/LICENSE.MIT",
    "docs/M20_SDK.md": "docs/game/M20_SDK.md",
    "docs/MODULES.md": "docs/game/MODULES.md",
    "include/abi.hpp": "game/plugins/abi.hpp",
    "include/host.hpp": "game/release/sdk/host.hpp",
    "example/check.cpp": "game/release/sdk/example/check.cpp",
    "example/CMakeLists.txt": "game/release/sdk/example/CMakeLists.txt",
    "example/counter.cpp": "game/plugins/counter.cpp",
}


def check(ok, context):
    if not ok:
        raise ValueError(context)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def save(path, data):
    with path.open("x", encoding="utf8", newline="\n") as out:
        json.dump(data, out, indent=2)
        out.write("\n")


def tree(root):
    return {p.relative_to(root).as_posix(): digest(p) for p in sorted(root.rglob("*")) if p.is_file()}


def suffix(system):
    return ".exe" if system == "windows" else ""


def check_metadata(record, system, snapshot):
    sdk, installer = record["sdk"], record["installer"]
    for item, role in ((sdk, "sdk"), (installer, "installer")):
        check(item["role"] == role and item["platform"] == system+"-x64" and
              item["protocol"] == "1.0", (system, role))
    check(installer["test_build"] is False and set(installer["products"]) ==
          {"editor", "sdk", "player", "server"}, "fault-injection build or incomplete installer")
    check(sdk["abi"] == 1 and sdk["provides"] == ["b3d.counter/1"] and sdk["native_code"] is True,
          "unsupported SDK")
    lib = "lib/b3d_sdk.lib" if system == "windows" else "lib/libb3d_sdk.a"
    check(set(record["sdk_files"]) == {*SOURCE_FILES, lib, "b3d-sdk"+suffix(system)}, "SDK file list")
    for target, source in SOURCE_FILES.items():
        check(record["sdk_files"][target] == snapshot[source], target)


def build(root, system, jobs, run):
    source = root/"source"/"game"/"release"
    compiler = shutil.which("cl") if system == "windows" else "clang++"
    check(compiler, "run build_m6.ps1 -EnvironmentOnly")
    result = {"snapshot_sha256": digest(root/"snapshot.json"), "configuration": {}}
    out = root/"support"/system/"sdk-dist"
    check(not out.exists(), "SDK output already exists")
    for key in ("install", "sdk"):
        folder = root/(system+"-"+key)
        flags = ["-DCMAKE_BUILD_TYPE=Release", f"-DCMAKE_CXX_COMPILER={compiler}"]
        if key == "install":
            flags.append("-DB3D_INSTALL_FAULT_TEST=OFF")
        run(key+"-configure", ["cmake", "-S", source/key, "-B", folder, "-G", "Ninja", *flags])
        run(key+"-build", ["cmake", "--build", folder, "--parallel", jobs, "--target", "b3d-"+key])
        cache = folder/"CMakeCache.txt"
        settings = cache.read_text(encoding="utf8").splitlines()
        check("CMAKE_BUILD_TYPE:STRING=Release" in settings, key+" build type")
        if key == "install":
            check("B3D_INSTALL_FAULT_TEST:BOOL=OFF" in settings, "fault injection enabled")
        result["configuration"][key] = {"cache_sha256": digest(cache), "ninja_sha256": digest(folder/"build.ninja")}
    run("sdk-stage", ["cmake", "--install", root/(system+"-sdk"), "--component", "sdk", "--prefix", out])
    installer = root/(system+"-install")/("b3d-install"+suffix(system))
    result["installer"] = read(run("installer-caps", [installer, "capabilities"]))
    result["installer_sha256"] = digest(installer)
    result["sdk"] = read(run("sdk-caps", [out/("b3d-sdk"+suffix(system)), "capabilities"]))
    result["sdk_files"] = tree(out)
    check_metadata(result, system, read(root/"snapshot.json"))
    save(root/(system+"-support.json"), result)


def portable_flags(folder, game, installer=False):
    """核對每個 MSVC 編譯單元的可攜路徑，包含獨立建置的兩個安裝器單元。"""
    rules = (folder/"build.ninja").read_text(encoding="utf8").replace("$:", ":").replace("$ ", " ")
    rules = rules.replace("\\", "/")
    if not installer:
        cache = (folder/"CMakeCache.txt").read_text(encoding="utf8").splitlines()
        check("B3D_PORTABLE_RELEASE:BOOL=ON" in cache and "B3D_EDITOR_ROOT" not in rules,
              (folder, "portable release required"))
    markers = ("/experimental:deterministic", f"/pathmap:{game.resolve().as_posix()}=game",
               f"/pathmap:{folder.resolve().as_posix()}=build")
    objects = re.findall(r"^build [^\n]*: CXX_COMPILER__[^\n]*\n(?:  [^\n]*\n)+", rules, re.M)
    check(len(objects) == 2 if installer else bool(objects), (folder, "compiler rules"))
    for block in objects:
        flags, = (line for line in block.splitlines() if line.startswith("  FLAGS = "))
        # 主專案也會產生 SDK 靜態庫規則，該庫另有相對路徑映射。
        required = markers
        if not installer and block.startswith("build sdk/CMakeFiles/b3d_sdk.dir/"):
            required += (f"/pathmap:{folder.resolve().as_posix()}=.",)
        check(flags.count("/pathmap:") == len(required)-1 and
              all(" "+key+" " in flags.replace('"', '')+" " for key in required),
              (folder, "portable flags", block.splitlines()[0]))


def authority_fingerprint(folder):
    rules = (folder/"build.ninja").read_text(encoding="utf8")
    ids = set(re.findall(r'B3D_NET_BUILD=[^a-f0-9\s]*([a-f0-9]{64})', rules))
    check(len(ids) == 1, (folder, "expected one network build fingerprint"))
    return ids.pop()


def verify_build(root, system):
    snapshot = digest(root/"snapshot.json")
    portable = read(root/"profile.json").get("previous") in PORTABLE_BASELINES
    networked = read(root/"profile.json").get("previous") in NETWORK_BASELINES
    if portable and system == "windows":
        for folder in ("windows", "windows-server", "windows-install"):
            portable_flags(root/folder, root/"source/game", folder == "windows-install")
    support = read(root/(system+"-support.json"))
    check(support["snapshot_sha256"] == snapshot, "support snapshot")
    check_metadata(support, system, read(root/"snapshot.json"))
    for component in ("install","sdk"):
        folder = root/(system+"-"+component)
        config = support["configuration"][component]
        check(config["cache_sha256"] == digest(folder/"CMakeCache.txt") and
              config["ninja_sha256"] == digest(folder/"build.ninja"), (system, component))
    installer = root/(system+"-install")/("b3d-install"+suffix(system))
    check(support["installer_sha256"] == digest(installer), system+" installer")
    check(support["sdk_files"] == tree(root/"support"/system/"sdk-dist"), system+" SDK")
    result = {"support": support}
    for key, role in ((system, "editor"), (system+"-server", "server")):
        folder = root/key
        record = read(folder/"compiled.json")
        check(record["snapshot_sha256"] == snapshot and record["cache_sha256"] == digest(folder/"CMakeCache.txt"),
              key+" native lock")
        modules = (folder/"b3d-modules.txt").read_text().splitlines()
        if networked:
            check({"network","world","advanced","assets"}.issubset(modules), key+" missing network dependencies")
            check(authority_fingerprint(folder) == authority_fingerprint(root/(system+"-server")),
                  key+" network build mismatch")
        check(record["modules"] == modules and {"animation","effects","physics","play","npc"}.issubset(modules),
              key+" missing modules")
        for name, expected in record["binaries"].items():
            check(digest(folder/name) == expected, (key, name))
        if role == "editor":
            if portable:
                check("advanced" in modules, "M16 probes unavailable")
            check(record["shaders"] == tree(folder/"shaders") and "trial" in modules, "shader or trial mismatch")
            check(record["embedded_shaders"] == embedded_shaders(folder, system), "embedded shader mismatch")
        result[role] = record
    return result


def embedded_shaders(folder, system):
    if system != "windows":
        return {}
    generated = folder/"generated"
    required = ("m13_skin_dxil.h", "m13_skin_spv.h", "player_sun_dxil.h")
    return {name: digest(generated/name) for name in required}


def prior_release(root, project):
    """舊版快照未記錄前版名稱，沿用原先固定的 Tide。"""
    profile = read(root/"profile.json")
    expected = {"profile":"breakwater", "snapshot_sha256":digest(root/"snapshot.json")}
    previous = profile.get("previous", "tide")
    if previous in RESEARCH_BASELINES:
        expected["previous"] = previous
        snapshot = read(root/"snapshot.json")
        check(set(RESEARCH_REQUIRED).issubset(snapshot), "missing research inputs")
        check(tree(root/"source") == snapshot, "research snapshot changed")
        check(not (root/"python-input.json").exists(), "editor must match research snapshot")
    check(profile == expected, "invalid native build profile")
    return read(project/f"docs/game/M20_{previous.upper()}_INTEGRATION.json")


def stage(root, previous, index, project):
    """只沿用已驗證前版的 Windows Python 及 Linux 啟動器。"""
    sys.path.insert(0, str(project))
    from b3d import m20_archive
    lock = prior_release(root, project)
    check(digest(index) == lock["evidence_sha256"]["packages/index.json"], "prior release index")
    data = read(index)
    check(data["release_id"] == lock["release_id"], "prior release ID")
    output, options = root/"support", []
    for system in SYSTEMS:
        record = verify_build(root, system)
        options.extend(["--"+system+"-installer", root/(system+"-install"), record["support"]["installer_sha256"]])
        package, = [p for p in data["packages"] if p["product"] == "editor" and p["platform"] == system+"-x64"]
        manifest = m20_archive.verify(index.parent/package["filename"], package)
        retained = {r["path"]: r["sha256"] for r in manifest["files"]
                    if r["path"].startswith("python/") or r["path"] == "b3d-editor"}
        check(retained, system+" previous runtime")
        dest = output/system/"editor-dist"
        if not dest.exists():
            dest.mkdir()
            for name, expected in retained.items():
                src = previous/system/"editor-dist"/name
                check(digest(src) == expected, name)
                (dest/name).parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(src, dest/name)
        check(tree(dest) == retained, system+" runtime digest mismatch")
    return output, options


def check_inputs(root, staging):
    for system in SYSTEMS:
        data = verify_build(root, system)
        folder, ext = staging/system, suffix(system)
        check(tree(folder/"sdk-dist") == data["support"]["sdk_files"], "staged SDK")
        check(digest(folder/("b3d-install"+ext)) == data["support"]["installer_sha256"], "staged installer")
        player = "b3d-island"+ext
        host = folder/"editor-dist/.runtime/game/build"
        compiled = data["editor"]["binaries"]
        check(digest(folder/player) == digest(host/player) == compiled[player] and
              digest(host/"b3d-game.exe") == compiled["b3d-game"+ext], "staged editor")
        if read(root/"profile.json").get("previous") in NETWORK_BASELINES:
            server = "b3d-server"+ext
            check(digest(host/server) == data["server"]["binaries"][server] and
                  not (host/("b3d-client"+ext)).exists(), "editor network binaries")
        for name, expected in data["server"]["binaries"].items():
            check(digest(folder/name) == expected, name)


def portable_files(root, output, files):
    """只掃描該候選的 Windows 原生產品，內含的既有 Python 執行環境另行驗證。"""
    checked = {}
    for (system, product), inventory in files.items():
        if system != "windows":
            continue
        for path, expected in inventory.items():
            if path.startswith("python/") or not path.lower().endswith((".exe", ".dll", ".lib")):
                continue
            raw = (output/"離線 測試/windows-x64"/product/path).read_bytes()
            check(hashlib.sha256(raw).hexdigest() == expected, path)
            lowered = raw.lower()
            for encoding in ("utf-8","utf-16le"):
                check(root.name.encode(encoding).lower() not in lowered, (product, path, "embedded build folder"))
            checked[product+"/"+path] = expected
    check("editor/b3d-editor.exe" in checked, "missing portable editor")
    return checked


def portable_probe(root, output, files):
    checked = portable_files(root, output, files)
    with tempfile.TemporaryDirectory(dir=output) as folder:
        launcher = Path(folder)/"b3d-editor.exe"
        shutil.copyfile(output/"離線 測試/windows-x64/editor/b3d-editor.exe", launcher)
        check(digest(launcher) == checked["editor/b3d-editor.exe"], "launcher copy mismatch")
        result = subprocess.run([str(launcher), "--help"], cwd=folder, capture_output=True, timeout=15)
        check(result.returncode == 1 and b"CAPABILITY_UNAVAILABLE: missing game/editor/launcher.py"
              in result.stderr, "missing launcher must not fall back to worktree")
    return dict(files=checked, missing_launcher="CAPABILITY_UNAVAILABLE")


def verify_package(root, output, index):
    records = {system:verify_build(root, system) for system in SYSTEMS}
    files = {}
    for item in index["packages"]:
        manifest = output/"離線 測試"/item["platform"]/item["product"]/"manifest.json"
        check(digest(manifest) == item["manifest_digest"], item["filename"])
        files[item["platform"].split("-")[0], item["product"]] = {
            f["path"]:f["sha256"] for f in read(manifest)["files"]}
    verify_files(records, files, read(root/"snapshot.json"),
                 networked=read(root/"profile.json").get("previous") in NETWORK_BASELINES)
    report = dict(release_id=index["release_id"], platforms=records, snapshot_sha256=digest(root/"snapshot.json"))
    if read(root/"profile.json").get("previous") in PORTABLE_BASELINES:
        report["portable"] = portable_probe(root, output, files)
    save(output/"rebuilt.json", report)


def network_boundary(files, system):
    """專服產品和編輯器共用同一個無視窗專服，玩家連線工具只屬於玩家。"""
    ext = suffix(system)
    server, client = "b3d-server"+ext, "b3d-client"+ext
    embedded = ".runtime/game/build/"+server
    allowed = {"server":{server}, "editor":{embedded}, "player":{client}, "sdk":set()}
    for product, expected in allowed.items():
        actual = {name for name in files[system,product]
                  if Path(name).stem.lower() in {"b3d-server","b3d-client"}}
        check(actual == expected, (system, product, "network product boundary", actual))
    check(files[system,"editor"][embedded] == files[system,"server"][server], "dedicated authority mismatch")


def verify_files(records, files, snapshot, *, networked=False):
    allowed_sources = {name.replace("game/play/graph/lua/", "notices/sources/lua/")
                       .replace("game/vendor/nlohmann/", "notices/sources/nlohmann/"): value
                       for name,value in snapshot.items()
                       if name.startswith(("game/play/graph/lua/","game/vendor/nlohmann/"))}
    for system in SYSTEMS:
        ext = suffix(system)
        rebuild = records[system]
        if networked:
            network_boundary(files, system)
        support = rebuild["support"]
        check_metadata(support, system, snapshot)
        for product in ("player","editor","sdk","server"):
            inventory = files[system,product]
            check(inventory["b3d-install"+ext] == support["installer_sha256"], (system, product, "installer"))
            for name, value in inventory.items():
                if product == "sdk" and name in SOURCE_FILES:
                    continue
                if system == "windows" and product == "editor" and name.startswith("python/"):
                    # 舊版 Python 含 Tcl 與 venv 工具，stage 逐檔驗明，comparison 禁止差異。
                    continue
                if name.startswith("notices/sources/") or name.lower().endswith(
                        (".c",".cpp",".hpp",".h",".cmake",".ps1")):
                    check(allowed_sources.get(name) == value, (system, product, name))
                check(Path(name).stem not in {"memory_test", "m19_memory_probe"}
                      and not name.startswith(("tests/", "scripts/")), (system, product, name))
            if product in ("player","server"):
                check(not any(name.startswith(("game/", "b3d/")) for name in inventory),
                      (system, product, "editor files"))
        for name, expected in support["sdk_files"].items():
            check(files[system,"sdk"][name] == expected, name)
        payload = {name for name in files[system,"sdk"] if not name.startswith("notices/")}
        check(payload == {*support["sdk_files"], "NOTICE.md", "QUICKSTART.txt", "b3d-install"+ext},
              "unexpected SDK payload")
        for product, name in (("player","b3d-client"),("server","b3d-server")):
            check(files[system,product][name+ext] == rebuild["server"]["binaries"][name+ext], name)
        editor = files[system,"editor"]
        if set(RESEARCH_INPUTS).issubset(snapshot):
            expected = {k:v for k,v in snapshot.items() if k.startswith(("b3d/","game/editor/"))
                        and k.endswith((".py",".gltf"))
                        and not k.startswith(("b3d/game_commands_m20", "b3d/m20"))}
            check({k:v for k,v in editor.items() if k.startswith(("b3d/","game/"))} == expected,
                  system+" editor source mismatch")
        host = ".runtime/game/build/"
        compiled = rebuild["editor"]["binaries"]
        check(editor[host+"b3d-game.exe"] == compiled["b3d-game"+ext] and
              files[system,"player"]["b3d-player"+ext] == editor[host+"b3d-island"+ext]
              == compiled["b3d-island"+ext], system+" editor payload")
        if ext:
            check(editor["b3d-editor.exe"] == compiled["b3d-editor.exe"], "Windows launcher")
        for name in ("vs.spv","ps.spv",*(("vs.dxil","ps.dxil") if ext else ())):
            check(files[system,"player"]["shaders/"+name] == editor[host+"shaders/"+name] ==
                  rebuild["editor"]["shaders"][name], name)
