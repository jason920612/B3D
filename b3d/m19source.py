"""本地信任的遊戲研究。只將白名單來源的已核對位元組寫入新樹。"""
from difflib import unified_diff
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

from . import B3DError
from .m19state import digest, directory, file_digest, load, locked, save

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ["assets", "physics", "play", "trial"]
SCORER = ["npc_clearance"]
SCORER_SUITE = "npc_clearance_v1"
SCORER_PATH = "game/npc/clearance/clearance.cpp"
SCORER_ABI = "game/npc/steer_policy.h"
EDIT = r"game/(?:src/[a-zA-Z][a-zA-Z0-9_]*\.(?:cpp|hpp)|trial/query\.hpp)"
# Only existing, reviewed first-party units compiled into the research host.
# New files under these directories do not inherit permission automatically.
MODULE_FILES = {
    "assets": "loader.cpp loader.hpp",
    "physics": ("ccd.cpp ccd.hpp character.cpp character.hpp query.cpp query.hpp "
                "solver.cpp solver.hpp vehicle.cpp vehicle.hpp world.cpp world.hpp"),
    "play": ("controls.cpp controls.hpp island.cpp island.hpp quest.cpp quest.hpp session.cpp session.hpp "
             "npc_intent.hpp npc_motion.hpp walk.hpp audio/bank.cpp audio/island.cpp audio/island.hpp "
             "audio/mixer.cpp audio/mixer.hpp graph/graph.cpp graph/graph.hpp"),
    "lighting": "material.cpp material.hpp",
    "world": "coordinates.cpp environment.cpp environment.hpp generate.cpp generate.hpp stream.cpp stream.hpp",
    "animation": "motion.cpp motion.hpp pose.cpp pose.hpp rag.cpp rag.hpp",
    "npc": ("decision.cpp nav.cpp nav.hpp steer.cpp steer.hpp session.cpp lod.cpp lod.hpp "
            "city.cpp city.hpp city_nav.hpp city_neighbors.hpp city_priority.hpp city_workers.hpp"),
    "network": "live.cpp live.hpp simulation.cpp simulation.hpp",
    "advanced": "temporal.cpp temporal.hpp trace.cpp trace.hpp",
    "effects": ("column.cpp common.hpp deform.cpp fender.cpp fender.hpp fracture.cpp "
                "liquid.cpp visual.cpp volume.cpp"),
}
MODULE_EDIT = frozenset(f"game/{module}/{path}" for module, files in MODULE_FILES.items()
                        for path in files.split())


def editable(tree, name, modules=None):
    if modules == SCORER:
        return name == SCORER_PATH and name in tree
    if name in MODULE_EDIT:
        module = name.split("/")[1]
        if module == "npc" and name.startswith("game/npc/city"):
            if not all(f"game/{m}/module.cmake" in tree for m in ("physics", "play")):
                return False
        return name in tree and f"game/{module}/module.cmake" in tree
    return (bool(re.fullmatch(EDIT, name)) and not (ROOT / name).is_reserved()
            and (name in tree or ("game/src/main.cpp" in tree and name.startswith("game/src/"))))


EXT = {".h", ".hpp", ".cpp", ".c", ".inl", ".cmake", ".MIT", ".hlsl"}
EXPIRED = "PLAN_EXPIRED"
INVALID = "INVALID_ARGUMENT"


def check(condition, message, code=INVALID, **details):
    if not condition:
        raise B3DError(code, message, details)


def native_modules(modules):
    return ["physics", "npc"] if modules == SCORER else modules


def steering_policy(tree):
    platform = "windows-x64" if sys.platform == "win32" else "linux-x64"
    check(SCORER_PATH in tree and SCORER_ABI in tree and
          "game/npc/clearance/registration.cmake" in tree,
          "缺少轉向評分器來源或登錄設定。", "CAPABILITY_UNAVAILABLE")
    header = sha256(tree[SCORER_ABI]).hexdigest()
    source = sha256(tree[SCORER_PATH]).hexdigest()
    pin = sha256(f"clearance.v1:{header}:{source}:{platform}".encode()).hexdigest()
    return dict(module_id="clearance.v1", digest=pin, platform=platform,
                header_sha256=header, source_sha256=source)


def scorer_artifacts(out, tree, modules, artifacts):
    if modules != SCORER:
        return {}
    policy = steering_policy(tree)
    library = out / ("b3d_npc_clearance.lib" if sys.platform == "win32" else "libb3d_npc_clearance.a")
    registration = out / "generated" / "npc_clearance.hpp"
    for path in (library, registration):
        check(path.resolve() == path and path.is_file(), "轉向評分器產物缺失。", "EXECUTION_FAILED")
        artifacts[str(path)] = file_digest(path)
    binary = artifacts[str(library)]
    expected = ["#pragma once", f'#define B3D_CLEARANCE_DIGEST "{policy["digest"]}"',
                f'#define B3D_CLEARANCE_BINARY "{binary}"']
    check(registration.read_text(encoding="utf8").splitlines() == expected,
          "轉向評分器的來源或靜態庫與登錄摘要不符。", EXPIRED)
    return dict(steering_policy=dict(policy, binary_sha256=binary, library=str(library),
                                     registration=str(registration)))


def source_tree(modules):
    modules = native_modules(modules)
    game = ROOT / "game"
    if modules in (["trial"], ["memory"]):
        paths = (["game/trial/benchmark.cpp", "game/trial/query.hpp"] if modules == ["trial"] else
                 ["game/src/memory.cpp", "game/src/memory.hpp", "game/tests/memory_test.cpp"])
        paths.append("scripts/build_m6.ps1")
        check(all((ROOT / p).resolve() == ROOT / p for p in paths),
              "來源不可透過連結改指。", "PERMISSION_DENIED")
        return {p: (ROOT / p).read_bytes() for p in paths}
    roots = ["src", "vendor", "plugins", "cmake", "linux"]
    if modules != ["core"]:
        for mod in modules:
            check(re.fullmatch("[a-z][a-z0-9_]*", mod) and (game / mod / "module.cmake").is_file(),
                  "找不到原生模組。", "CAPABILITY_UNAVAILABLE", module=mod)
            roots.append(mod)
    paths = [game / "CMakeLists.txt", game / "modules.cmake",
             ROOT / "scripts/build_m6.ps1", ROOT / "scripts/build_game.ps1"]
    if modules == DEFAULT:
        paths.append(game / "tests/memory_test.cpp")
    if "play" in modules:
        # play/graph 在 CMake 產生階段就需要這個外部測試來源。
        paths.append(ROOT / "tests/test_m10_graph.cpp")
    elif "npc" in modules and "physics" in modules:
        # NPC session uses these header-only motion adapters even without M10.
        paths.extend(game / "play" / name for name in ("npc_intent.hpp", "npc_motion.hpp"))
    if "lighting" in modules:
        # Linux CPU lighting uses the scene loader and dispatch even without
        # the SDL player. Pin the same read-only sources on both platforms.
        paths.extend(game / "render" / name for name in (
            "api.hpp", "dispatch.cpp", "graph7.hpp", "shader.hpp", "scene.cpp",
            "scene.hpp", "island.inl", "assets_scene.cpp", "preview_lights.hpp"))
    for folder in roots:
        paths.extend(p for p in (game / folder).rglob("*")
                     if (p.suffix in EXT or p.name == "CMakeLists.txt") and p.is_file())
    result = {}
    for path in sorted(paths):
        check(path.resolve() == path, "來源不可透過連結改指。", "PERMISSION_DENIED")
        result[path.relative_to(ROOT).as_posix()] = path.read_bytes()
    return result


def hashes(tree):
    return {k: sha256(v).hexdigest() for k, v in tree.items()}


def snapshot(d, base, modules):
    manifest = load(d, base, default={})
    if not manifest:
        check(base == "baseline", "未登錄的建置。", "NOT_FOUND")
        modules = modules or DEFAULT
        tree = source_tree(modules)
    else:
        check(manifest.get("build_id") == base and manifest.get("source_files"), "無效建置。")
        check(not modules or modules == manifest["modules"], "此基準已固定模組集合。", EXPIRED)
        modules = manifest["modules"]
        root = Path(manifest["source_root"])
        tree = {}
        for name, expected in manifest["source_files"].items():
            path = root / name
            check(path.is_file() and path.resolve() == path and path.is_relative_to(root),
                  "來源已遺失。", EXPIRED, path=name, expected=expected)
            tree[name] = path.read_bytes()
        check(hashes(tree) == manifest["source_files"], "建置來源已變動。", EXPIRED)
    return modules, tree, digest({"modules": modules, "files": hashes(tree)})


def change_source(tree, changes, modules=None):
    candidate, lines, seen = tree.copy(), [], set()
    for change in changes:
        name, action = change["path"], change["action"]
        check(editable(tree, name, modules) and (modules != SCORER or action == "replace"),
              "此處不允許修改。", "PERMISSION_DENIED", path=name)
        check(name.lower() not in seen, "同一路徑只允許修改一次。")
        seen.add(name.lower())
        old = tree.get(name)
        check((old is None) == (action == "add") and
              (old is not None or name.lower() not in {s.lower() for s in tree}) and
              change["old_digest"] == (sha256(old).hexdigest() if old is not None else None),
              "舊檔案摘要不符。", EXPIRED, path=name)
        check((action == "delete") == ("content" not in change), "增改需要內容，刪除不可附內容。")
        if action == "delete":
            del candidate[name]
        else:
            candidate[name] = change["content"].encode()
        lines.extend(unified_diff((old or b"").decode().splitlines(True),
                                  change.get("content", "").splitlines(True),
                                  "a/" + name, "b/" + name))
    check(candidate != tree, "補丁必須改變來源。")
    return candidate, "".join(lines)


def preview(d, op, base, p):
    modules, tree, sid = snapshot(d, base, p.get("modules"))
    if op == "source":
        names = p["paths"] or sorted(tree)
        cursor, limit = p.get("cursor", 0), p.get("limit", 32)
        files = []
        for name in names[cursor:cursor + limit]:
            check(name in tree, "未列在來源清單。", "NOT_FOUND", path=name)
            item = dict(path=name, digest=sha256(tree[name]).hexdigest(),
                        editable=editable(tree, name, modules), bytes=len(tree[name]))
            if p["paths"]:
                item["content"] = tree[name].decode()
            files.append(item)
        policy = dict(steering_policy=steering_policy(tree)) if modules == SCORER else {}
        return dict(build_id=base, modules=modules, source_digest=sid, files=files, **policy,
                    next_cursor=cursor + limit if cursor + limit < len(names) else None)
    check(sid == p["source_digest"], "來源已改變。", EXPIRED)
    candidate, diff = change_source(tree, p["changes"], modules)
    result = dict(**p, build_id=base, diff=diff,
                  candidate_source_digest=digest({"modules": modules, "files": hashes(candidate)}))
    result["modules"] = modules
    if modules == SCORER:
        result["candidate_steering_policy"] = steering_policy(candidate)
    result["patch_id"] = "patch-" + digest(result)
    save(d, result["patch_id"], result)
    return result


def plan_research(d, base, p):
    patch = load(d, p["patch_id"])
    check(patch.get("build_id") == base and patch.get("source_digest") == p["source_digest"],
          "補丁與基準不符。", EXPIRED)
    modules, tree, sid = snapshot(d, base, patch["modules"])
    check(sid == p["source_digest"], "研究來源已變動。", EXPIRED)
    paths = [c["path"] for c in patch["changes"]]
    impacted = ["M19-A05", "M19-A08"]
    if any(n.startswith("game/src/") for n in paths):
        impacted.extend(["M06", "M19-A01", "M19-A02", "M19-A03"])
    if "game/trial/query.hpp" in paths:
        impacted.extend(["M09", "M19-A06"])
    if "game/src/memory.cpp" in paths:
        impacted.append("memory_test")
    limits = {"max_wall_seconds": 900, "max_candidates": 1, "max_cases": 100,
              "max_storage_bytes": 2**30, **p["budget"]}
    result = dict(**p, build_id=base, modules=modules, read_set=hashes(tree),
                  changed_paths=paths, affected_tests=impacted,
                  required_suites=[p["suite_id"]], risk="native_code",
                  candidate_source_digest=patch["candidate_source_digest"],
                  estimated_source_bytes=sum(map(len, tree.values())),
                  stop_on=["budget", "build_failure", "missing_evidence"],
                  rollback_build_id=base, comparison="same_modules_worlds_inputs_platform")
    result["budget"] = limits
    if modules == SCORER or p["suite_id"] == SCORER_SUITE:
        check(modules == SCORER and p["suite_id"] == SCORER_SUITE, "轉向研究須搭配 npc_clearance_v1。")
        result["candidate_steering_policy"] = patch["candidate_steering_policy"]
    from .m19_module_impact import extend_plan
    extend_plan(result, d)
    if p["gates"].get("profile") == "memory_stats_v1":
        from .m19profile import contract
        result["validation_profile"] = contract()
    result["research_plan_id"] = "rp-" + uuid4().hex
    save(d, result["research_plan_id"], result)
    return result


def storage(path):
    total = 0
    def missing(exc):
        if not isinstance(exc, FileNotFoundError):
            raise exc
    for directory_name, _, files in os.walk(path, onerror=missing):
        for name in files:
            try:
                total += (Path(directory_name) / name).stat().st_size
            except FileNotFoundError:
                # CMake 會在探測完成後刪除 TryCompile 暫存檔。
                continue
    return total


def build_jobs():
    # A shared workstation may reduce the original two-job ceiling.
    jobs = os.environ.get("B3D_RESEARCH_JOBS", "2")
    check(jobs in ("1", "2"), "B3D_RESEARCH_JOBS 僅支援 1 或 2。")
    return jobs


def compile_tree(folder, tree, modules, deadline, quota):
    if sys.platform == "linux":
        from . import m19linux
        return m19linux.compile_tree(folder, tree, modules, deadline, quota)
    if modules in (["trial"], ["memory"]):
        from .m19compiler import compile_benchmark
        return compile_benchmark(folder, tree, deadline, quota, modules)
    folder.mkdir()
    for name, data in tree.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    out = folder / "out"
    native = native_modules(modules)
    if "npc" in native:
        # The headless NPC host has no CTest targets. Seed only its fresh
        # private cache so CMake does not require the M14 test harness.
        out.mkdir()
        cache = b"BUILD_TESTING:BOOL=OFF\n"
        if modules == SCORER:
            cache += b"B3D_NPC_CLEARANCE:BOOL=ON\n"
        (out / "CMakeCache.txt").write_bytes(cache)
    target = "b3d-game"
    probes = ({"memory_test": "memory_test", "memory_probe": "m19_memory_probe"}
              if modules == DEFAULT and "game/trial/memory_probe.cpp" in tree else {})
    if "network" in modules:
        probes.update(network_server="b3d-server", network_client="b3d-client")
    targets = ",".join([target, *probes.values()])
    script = "build_m6.ps1" if modules == ["core"] else "build_game.ps1"
    # 背景工作可能沒有主控台。以獨立、隱藏的 UTF-8 主控台保留
    # 本機化 MSVC 的 /showIncludes 前綴，避免 CMake 遺漏 rules.ninja。
    command = (r"$ErrorActionPreference='Stop'; chcp.com 65001 | Out-Null; "
               rf"& .\scripts\{script} -BuildDir .\out -Jobs {build_jobs()} -Target {targets}")
    if modules != ["core"]:
        check(all(re.fullmatch("[a-z][a-z0-9_]*", name) for name in modules), "無效的模組名稱。")
        command += f" -Modules '{','.join(native)}' -Headless"
    args = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command]
    log = folder / "build.log"
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    with log.open("wb") as stream:
        proc = subprocess.Popen(args, cwd=folder, stdout=stream, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, startupinfo=startup,
                                creationflags=subprocess.CREATE_NEW_CONSOLE)
        while proc.poll() is None:
            if time.monotonic() > deadline or storage(folder) > quota:
                subprocess.run(["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
                               stdout=stream, stderr=subprocess.STDOUT)
                raise B3DError("RESOURCE_EXHAUSTED", "研究建置達到預算上限。", {"log": str(log)})
            time.sleep(0.5)
    exe = out / (target + ".exe")
    check(proc.returncode == 0 and exe.is_file(), "隔離編譯失敗。", "EXECUTION_FAILED",
          log=str(log), exit_code=proc.returncode,
          diagnostic=log.read_bytes()[-3000:].decode("utf8", "replace"))
    check(storage(folder) <= quota and time.monotonic() <= deadline,
          "建置超過預算。", "RESOURCE_EXHAUSTED", log=str(log))
    files = hashes(tree)
    check(all(file_digest(folder / k) == v for k, v in files.items()), "工作樹已改變。", EXPIRED)
    caches = (out / "CMakeCache.txt").read_text("utf8").splitlines()
    tools = {}
    for line in caches:
        if line.startswith(("CMAKE_CXX_COMPILER:","CMAKE_MAKE_PROGRAM:","CMAKE_COMMAND:","CMAKE_LINKER:")):
            key, path = line.split("=", 1)
            tools[key.split(":")[0]] = {"path": path, "sha256": file_digest(path)}
    compiler = next((out / "CMakeFiles").glob("*/CMakeCXXCompiler.cmake"))
    tools["settings"] = [s for s in compiler.read_text("utf8").splitlines()
                         if s.startswith(("set(CMAKE_CXX_COMPILER_VERSION ", "set(CMAKE_CXX_COMPILER_ID "))]
    extra = {key: str(out / (name + ".exe")) for key, name in probes.items()}
    check(all(Path(path).is_file() for path in extra.values()), "缺少研究測量程式。", "EXECUTION_FAILED")
    artifacts = {str(path): file_digest(path) for path in [exe, log, *extra.values(), *out.glob("b3d_counter_*.dll")]}
    extra.update(scorer_artifacts(out, tree, modules, artifacts))
    return dict(executable=str(exe), sha256=artifacts[str(exe)], artifacts=artifacts, **extra,
                source_root=str(folder), source_files=files, log=str(log), command=args,
                source_digest=digest({"modules": modules, "files": files}), modules=modules,
                toolchain=tools, toolchain_digest=digest(tools),
                dependencies={k: v for k, v in files.items() if k.startswith("game/vendor/")})


def build(d, key):
    plan = load(d, key)
    check(plan.get("research_plan_id") == key and key.startswith("rp-"), "非研究計畫。")
    patch = load(d, plan["patch_id"])
    modules, tree, sid = snapshot(d, plan["build_id"], plan["modules"])
    check(sid == plan["source_digest"] and hashes(tree) == plan["read_set"], "來源已改變。", EXPIRED)
    candidate, _ = change_source(tree, patch["changes"], modules)
    if modules == SCORER:
        check(plan.get("suite_id") == SCORER_SUITE and
              plan.get("candidate_steering_policy") == patch.get("candidate_steering_policy") ==
              steering_policy(candidate), "轉向評分器計畫或來源鎖已改變。", EXPIRED)
    cid = digest({"modules": modules, "files": hashes(candidate)})
    check(plan["candidate_source_digest"] == cid == patch["candidate_source_digest"],
          "補丁摘要已改變。", EXPIRED)
    check(os.environ.get("B3D_RESEARCH_TRUSTED_DIGEST") == cid,
          "本機無不受信任建置沙箱，僅能建置已明確信任的來源摘要。",
          "CAPABILITY_UNAVAILABLE", candidate_source_digest=cid)
    if sys.platform == "linux":
        from . import m19linux
        m19linux.preflight(modules)
    else:
        check(os.name == "nt" and shutil.which("powershell.exe"), "需要 Windows 和 MSVC 或 Linux 原生工具鏈。",
              "CAPABILITY_UNAVAILABLE")
    work = ROOT / ".runtime" / "m19" / "builds"
    check(work.resolve() == work, "不允許建置目錄改指。", "PERMISSION_DENIED")
    work.mkdir(exist_ok=True, parents=True)
    quota = plan["budget"]["max_storage_bytes"]
    check(shutil.disk_usage(work).free >= min(quota, 2**30) and quota >= sum(map(len, candidate.values())),
          "建置空間不足。", "RESOURCE_EXHAUSTED")
    deadline = time.monotonic() + plan["budget"]["max_wall_seconds"]
    with locked(d):
        attempts = load(d, "attempts-" + key, default=[])
        check(len(attempts) < plan["budget"]["max_candidates"], "已達建置次數上限。", "RESOURCE_EXHAUSTED")
        run = Path(tempfile.mkdtemp(dir=work))
        attempts.append(str(run))
        save(d, "attempts-" + key, attempts)
    if not load(d, plan["build_id"], default={}):
        baseline = compile_tree(run / "base", tree, modules, deadline, quota)
        baseline.update(build_id="baseline", changed_paths=[])
        with locked(d):
            old = load(d, "baseline", default={})
            if not old:
                save(d, "baseline", baseline)
            else:
                check(old["source_digest"] == sid, "基準已改變。", EXPIRED)
    result = compile_tree(run / "candidate", candidate, modules, deadline, quota - storage(run))
    result.update(build_id="candidate-" + uuid4().hex, base_build_id=plan["build_id"],
                  research_plan_id=key, patch_id=plan["patch_id"], changed_paths=plan["changed_paths"])
    save(d, result["build_id"], result)
    return result


def inspect_build(d, base, p):
    manifest = load(d, base)
    check(manifest.get("build_id") == base and "source_files" in manifest, "需要建置識別碼。")
    result = dict(manifest=manifest, channels=load(d, "channels", default={}),
                  validations=load(d, "validations", default={}), history=[])
    while manifest.get("research_plan_id"):
        plan = load(d, manifest["research_plan_id"])
        result["history"].append(dict(plan=plan, patch=load(d, plan["patch_id"])))
        manifest = load(d, manifest["base_build_id"])
    result["missing"] = [{"path": k, "digest": v} for k, v in result["manifest"]["artifacts"].items()
                         if not Path(k).is_file() or file_digest(k) != v]
    fields = p.get("fields", result.keys())
    check(all(f in result for f in fields), "未知的建置欄位。")
    return {f: result[f] for f in fields}


def analyze(d, op, key, p):
    if op == "list":
        return {"items": list(load(d, "analyzers", default={}).values())}
    if op == "register":
        check(re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.-]{0,64}@[1-9][0-9]*", key), "使用名稱@正整數版本。")
        result = dict(analyzer_id=key, digest=digest(p), rule=p,
                      example={"samples": [{"tick": 0, "checkpoint": "door"},
                                           {"tick": p["min_ticks"], "checkpoint": "door"}]})
        with locked(d):
            tools = load(d, "analyzers", default={})
            check(tools.get(key, result) == result, "此版本不可改寫。", "REVISION_CONFLICT")
            tools[key] = result
            save(d, "analyzers", tools)
        return result
    tool = load(d, "analyzers", default={}).get(key)
    check(tool, "找不到分析工具。", "NOT_FOUND")
    rule, stalls, samples = tool["rule"], [], p["samples"]
    start = prev = samples[0]
    for sample in [*samples[1:], None]:
        if sample:
            check(sample["tick"] > prev["tick"], "tick 必須嚴格遞增。")
        if not sample or sample["checkpoint"] != prev["checkpoint"]:
            if (prev["tick"] - start["tick"] >= rule["min_ticks"]
                    and start["checkpoint"] not in rule.get("ignore", [])):
                stalls.append(dict(start, end_tick=prev["tick"]))
            start = sample
        prev = sample
    return dict(analyzer_id=key, digest=tool["digest"], input_digest=digest(p), stalls=stalls)


def execute(root, request):
    d = directory(root, request)
    op = request["operation"].split(".")[-1]
    key = (request.get("targets") or [None])[0]
    p = request.get("parameters", {})
    if op in ("source", "patch"):
        return preview(d, op, key, p)
    if op == "plan":
        return plan_research(d, key, p)
    if op == "build":
        return build(d, key)
    if op == "inspect":
        return inspect_build(d, key, p)
    return analyze(d, op, key, p)

