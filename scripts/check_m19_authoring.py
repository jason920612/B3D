"""以原封編輯器及獨立研究來源組裝測試。未明確批准候選摘要時只到權限拒絕。"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4


MEMORY = "game/src/memory.cpp"


def check(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def digest(data):
    return sha256(data).hexdigest()


def source_digest(modules, files):
    return digest(json.dumps(dict(modules=modules, files=files), sort_keys=True, separators=(",", ":")).encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="新建的驗收輸出目錄")
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--index-sha256", required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--bundle-sha256", required=True)
    parser.add_argument("--host", action="store_true", help="完整無視窗宿主，預設只編譯記憶體測試")
    parser.add_argument("--approve-candidate", help="已檢閱並准許在本機編譯的特定候選 SHA-256")
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir()
    root, ws = work / "app", work / "ws"
    platform = "windows-x64" if os.name == "nt" else "linux-x64"
    tool = Path(__file__).resolve().with_name("m19_authoring.py")
    invoke = [sys.executable, "-I", "-B", str(tool), "assemble", "--platform", platform,
              "--destination", str(root), "--index", str(args.index.resolve()),
              "--index-sha256", args.index_sha256, "--bundle", str(args.bundle.resolve()),
              "--bundle-sha256", args.bundle_sha256]
    setup = subprocess.run(invoke, cwd=work, capture_output=True)
    check(setup.returncode == 0, setup.stdout or setup.stderr)
    release = json.loads(setup.stdout)["result"]
    del release["location"]
    python = root / "python/python.exe" if os.name == "nt" else sys.executable

    def cli(*args, payload=None, approve=""):
        command = [str(python), "-B", "-s", "-E", "-X", "utf8", "-m", "b3d", *args, "--json"]
        result = subprocess.run(command, cwd=root, capture_output=True,
                                input=json.dumps(payload).encode() if payload else None,
                                env={**os.environ, "B3D_RESEARCH_TRUSTED_DIGEST": approve})
        check(result.stdout, result.stderr)
        reply = json.loads(result.stdout)
        with (work / "cli.jsonl").open("a", encoding="utf8") as log:
            print(json.dumps(dict(request=payload or list(args), response=reply)), file=log)
        return reply

    def run(op, target="baseline", *, approve="", denied=False, **parameters):
        request = dict(protocol="1.0", request_id=uuid4().hex, workspace=str(ws),
                       branch="main", operation="game.research." + op,
                       parameters=parameters, targets=[target])
        result = cli("execute", "--stdin", payload=request, approve=approve)
        if denied:
            check(not result["success"] and result["error"]["code"] == "CAPABILITY_UNAVAILABLE", result)
            return result["error"]["code"]
        check(result["success"], result.get("error"))
        return result["result"]

    init = cli("workspace", "init", "research", "--path", str(ws))
    check(init["success"], init)
    modules = ["assets", "physics", "play", "trial"] if args.host else ["memory"]
    source = run("source", paths=[MEMORY], modules=modules)
    row, = source["files"]
    old = "auto result = ledger_->totals;"
    check(row["content"].count(old) == 1 and row["content"].encode() == (root / MEMORY).read_bytes(),
          "Unexpected memory.cpp")
    content = row["content"].replace(old, old + "\n    result.holders.reserve(ledger_->allocations.size());")
    patch = run("patch", source_digest=source["source_digest"], modules=modules,
                changes=[dict(path=MEMORY, action="replace", old_digest=row["digest"], content=content)])
    plan = run("plan", hypothesis="按配置數預留持有人清單容量", source_digest=source["source_digest"],
               patch_id=patch["patch_id"], budget={"max_wall_seconds": 1800, "max_storage_bytes": 2**31},
               gates={"pairs": 10}, suite_id="lighthouse_route_v1" if args.host else "memory_v1",
               counterexamples=["多位讀者共用同一頁"], **({"worlds": ["harbor"], "seeds": [7]} if args.host else {}))
    reads = plan["read_set"]
    check(source_digest(modules, reads) == source["source_digest"] and
          all((root / n).resolve().is_relative_to(root) and digest((root / n).read_bytes()) == h
              for n, h in reads.items()), "Unexpected source tree")
    expected = {**reads, MEMORY: digest(content.encode())}
    approved = source_digest(modules, expected)
    check(approved == patch["candidate_source_digest"] == plan["candidate_source_digest"], "Unexpected change")
    denied = run("build", plan["research_plan_id"], denied=True)
    check(not (root / ".runtime/m19/builds").exists(), "Unexpected native work before approval")
    report = dict(assembly=release, index_sha256=args.index_sha256, bundle_sha256=args.bundle_sha256,
                  assembly_tool_sha256=digest(tool.read_bytes()), check_tool_sha256=digest(Path(__file__).read_bytes()),
                  modules=modules, read_count=len(reads), source_digest=source["source_digest"],
                  candidate_source_digest=approved, diff=patch["diff"], unauthorized=denied, compiled=False)
    if args.approve_candidate:
        check(args.approve_candidate.lower() == approved, "Approval does not match candidate")
        candidate = run("build", plan["research_plan_id"], approve=approved)
        current = run("inspect", candidate["build_id"])
        original = run("inspect")
        baseline = original["manifest"]
        check(not original["missing"] and not current["missing"] and
              current["manifest"]["source_files"] == expected and baseline["source_files"] == reads and
              current["history"][0]["patch"]["patch_id"] == patch["patch_id"] and
              all(Path(m["executable"]).resolve().is_relative_to(root / ".runtime/m19/builds")
                  and digest(Path(m["executable"]).read_bytes()) == m["sha256"]
                  for m in (baseline, candidate)) and candidate["sha256"] != baseline["sha256"] and
              all(digest((root / n).read_bytes()) == h for n, h in reads.items()), "Unexpected build evidence")
        report.update(compiled=True, baseline=baseline["sha256"], candidate=candidate["sha256"],
                      checked_builds=2, original_unchanged=True)
        if args.host:
            report["probes"] = {}
            for name, build in (("baseline", baseline), ("candidate", current["manifest"])):
                probes = {}
                for kind in ("memory_test", "memory_probe"):
                    path = Path(build[kind])
                    check(path.resolve().parent == Path(build["executable"]).resolve().parent and
                          digest(path.read_bytes()) == build["artifacts"][str(path)], "Missing research probe")
                    probes[kind] = build["artifacts"][str(path)]
                report["probes"][name] = probes
    (work / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
