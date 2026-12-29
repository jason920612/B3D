"""在 Windows 與同機 WSL 驗收已解壓的 M20 八包。不建置產品或切換通道。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from time import time_ns

from m20_compare import inventory
from m20_preview_report import build, require


ROOT = Path(__file__).resolve().parents[1]
STEPS = ("install", "author", "edit", "trace", "host", "route", "report")
SYSTEMS = ("windows", "linux")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def save(path, obj):
    with path.open("x", encoding="utf8", newline="\n") as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def pinned(path, expected):
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == expected.lower(), f"索引摘要不符 {path}")
    data = json.loads(raw)
    require(data["external_distribution"] is False, f"僅接受本機候選 {path}")
    return data


def unpacked(base, pin):
    path = base / "packages/index.json"
    data = pinned(path, pin)
    rid, members = inventory(path, qa_worlds=True)
    expected = {(s + "-x64", p) for s in SYSTEMS for p in ("player", "editor", "sdk", "server")}
    require(rid == data["release_id"] and len(members) == len(expected), "需要同版八包")
    results = {}
    for package in data["packages"]:
        key = package["platform"], package["product"]
        expected.remove(key)
        folder = base.joinpath("離線 測試", *key)
        require(folder.resolve(strict=True) == folder, f"封裝目錄重導 {folder}")
        name = package["filename"]
        require(digest(folder / "manifest.json") == package["manifest_digest"], name)
        files = members[name]
        for rel, item in files.items():
            source = folder / rel
            require(source.resolve(strict=True) == source and digest(source) == item["sha256"], source)
        actual = {f.relative_to(folder).as_posix() for f in folder.rglob("*") if f.is_file()}
        require(actual == set(files) | {"manifest.json"}, f"解壓目錄與清單不一致 {folder}")
        results[name] = dict(verified=len(files), manifest_digest=package["manifest_digest"])
    return dict(release_id=rid, index_sha256=pin, packages=results)


def relative(path):
    return path.resolve().relative_to(ROOT).as_posix()


def commands(args):
    base = relative(args.candidate)
    pin = ["--index-sha256", args.index_sha256]
    win = [sys.executable, "-X", "utf8", "-B"]
    wsl = ["wsl.exe", "-d", args.distro, "--exec"]
    result = {}
    for step in args.steps:
        if step == "report":
            continue
        script = f"scripts/m20_qa_{step}.py"
        if step in ("route", "edit"):
            command = [*win, script, base, *pin, "--distro", args.distro]
            if step == "route":
                command += ["--sessions", relative(args.sessions)]
            result[step] = {"cross": command}
            continue
        result[step] = {}
        for system in SYSTEMS:
            tools = args.tools.get(system, {})
            linux = system == "linux"
            env = []
            params = [script, base, *pin]
            if step == "install":
                params += ["--previous-index", relative(args.previous_index),
                           "--migration-index", relative(args.migration_index),
                           "--fault-tool", tools["fault_tool"], "--fault-sha256", tools["fault_sha256"]]
            elif step == "author":
                params += ["--blender", tools["blender"]]
            elif step == "trace":
                params = ["scripts/m20_runtime_trace.py", base, "--output", f"{base}/trace-{system}"]
                if tools.get("trace_tool"):
                    params += ["--tool", tools["trace_tool"]]
                if linux and tools.get("trace_lib"):
                    env = ["env", "LD_LIBRARY_PATH=" + tools["trace_lib"]]
                if not linux:
                    params += ["--backend", "d3d12"]
                params += ["--backend", "vulkan"]
            python = [*wsl, *env, "python3", "-X", "utf8", "-B"] if linux else win
            result[step][system] = python + params
    return result


def execute(logs, label, argv):
    start = time_ns()
    with (logs / (label + ".out")).open("xb") as out, (logs / (label + ".err")).open("xb") as err:
        run = subprocess.run(argv, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                             env={**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
                                  "PYTHONOPTIMIZE": "0"})
    row = dict(argv=argv, code=run.returncode, duration_s=(time_ns()-start)/1e9)
    save(logs / (label + ".json"), row)
    print(label, "exit", run.returncode, flush=True)
    return run.returncode


def qa(args):
    plan = commands(args)
    if args.plan:
        print(json.dumps(dict(steps=args.steps, commands=plan, require_editor_streams=args.require_editor_streams,
                              output=str(args.output) if args.output else None),
                         ensure_ascii=False, indent=2))
        return
    require(not plan or os.name == "nt", "實測入口需從 Windows 執行，WSL 由工具調度")
    base = args.candidate.resolve(strict=True)
    if "report" in args.steps:
        require(not os.path.lexists(args.output), f"請選擇新的摘要檔名 {args.output}")
        require(args.output.parent.is_dir(), "摘要輸出目錄不存在")
        for path in ("packages", "離線 測試"):
            require(not args.output.resolve().is_relative_to(base / path), "摘要必須放在產品目錄外")
    before = unpacked(base, args.index_sha256)
    for path, pin in ((args.previous_index, args.previous_sha256), (args.migration_index, args.migration_sha256)):
        if path:
            require(pinned(path, pin)["release_id"] != before["release_id"], f"版本相同 {path}")
    logs = base / "qa-runs" / str(time_ns())
    logs.mkdir(parents=True)
    print(logs, flush=True)
    save(logs / "plan.json", dict(steps=args.steps, commands=plan, release_id=before["release_id"],
                                  index_sha256=args.index_sha256, previous_sha256=args.previous_sha256,
                                  require_editor_streams=args.require_editor_streams,
                                  migration_sha256=args.migration_sha256))

    def group(step):
        print("start", step, flush=True)
        with ThreadPoolExecutor(max_workers=2) as pool:
            tasks = [pool.submit(execute, logs, step+"-"+system, argv)
                     for system, argv in plan[step].items()]
            require(all([t.result() == 0 for t in tasks]), f"{step} 未通過，請檢閱 {logs}")

    # 視窗案例避免同時接管焦點。安裝與復原採用隔離的暫存根，另行並行。
    with ThreadPoolExecutor(max_workers=1) as pool:
        install = pool.submit(group, "install") if "install" in plan else None
        for step in plan:
            if step != "install":
                group(step)
        if install:
            install.result()
    after = unpacked(base, args.index_sha256)
    require(before == after, "實測後產品發生變動")
    save(logs / "after-tests.json", after)
    if "report" in args.steps:
        pinned(args.previous_index, args.previous_sha256)
        summary = build(base, "install-editor-win.json", delivery=True,
                        previous_index=args.previous_index, authoring=True,
                        require_editor_streams=args.require_editor_streams)
        require(summary["release_id"] == before["release_id"], "彙整時版本變動")
        require(summary["evidence_sha256"]["packages/index.json"] == args.index_sha256, "彙整時索引變動")
        save(args.output, summary)
        print(summary["release_id"], args.output, digest(args.output), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--index-sha256", required=True, type=str.lower)
    for key in ("previous", "migration"):
        parser.add_argument(f"--{key}-index", type=Path)
        parser.add_argument(f"--{key}-sha256", type=str.lower)
    parser.add_argument("--sessions", type=Path, help="跨平台舊存檔資料夾")
    parser.add_argument("--tools", type=Path, help="兩平台工具設定 JSON")
    parser.add_argument("--distro", default="Ubuntu")
    parser.add_argument("--steps", nargs="+", choices=STEPS, default=STEPS)
    parser.add_argument("--output", type=Path, help="新建的完整驗收摘要")
    parser.add_argument("--require-editor-streams", action="store_true",
                        help="即使兩平台編輯器都未附專服，仍強制驗證串流證據")
    parser.add_argument("--plan", action="store_true", help="只列出預計命令，不啟動或驗證任何產品")
    args = parser.parse_args()
    if len(args.steps) != len(set(args.steps)):
        parser.error("階段不可重複")
    for key, mandatory in (("previous", bool({"install", "report"}.intersection(args.steps))),
                           ("migration", "install" in args.steps)):
        path, pin = getattr(args, key+"_index"), getattr(args, key+"_sha256")
        if (mandatory and not path) or bool(path) != bool(pin):
            parser.error(f"請一起提供 --{key}-index 與 --{key}-sha256")
    for pin in (args.index_sha256, args.previous_sha256, args.migration_sha256):
        if pin is not None and not re.fullmatch("[0-9a-f]{64}", pin):
            parser.error("SHA-256 需要 64 個十六進位字元")
    if "report" in args.steps and not args.output:
        parser.error("report 必須提供 --output")
    if "route" in args.steps and not args.sessions:
        parser.error("route 必須提供 --sessions")
    if {"install", "author"}.intersection(args.steps) and not args.tools:
        parser.error("install 或 author 必須提供 --tools")
    args.tools = json.loads(args.tools.read_text(encoding="utf-8-sig")) if args.tools else {}
    qa(args)


if __name__ == "__main__":
    main()
