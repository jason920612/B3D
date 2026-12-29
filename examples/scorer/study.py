"""Run separate planning, build and comparison steps via the public B3D CLI."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
SOURCE = "game/npc/clearance/clearance.cpp"
MODULES = ["npc_clearance"]


def cli(*args, packet=None, approved=None):
    env = dict(os.environ, B3D_BLENDER=".")
    env.pop("B3D_RESEARCH_TRUSTED_DIGEST", None)
    if approved is not None:
        if not re.fullmatch("[0-9a-f]{64}", approved):
            raise ValueError("Expected an independently reviewed candidate SHA-256")
        env["B3D_RESEARCH_TRUSTED_DIGEST"] = approved
    command = [sys.executable, "-B", "-E", "-s", "-X", "utf8", "-m", "b3d", *args, "--json"]
    proc = subprocess.run(command, cwd=ROOT, env=env, capture_output=True,
                          input=json.dumps(packet).encode() if packet else b"")
    if not proc.stdout:
        raise RuntimeError(proc.stderr.decode("utf8", "replace"))
    reply = json.loads(proc.stdout)
    if proc.returncode or not reply["success"]:
        print(json.dumps(reply))
        raise SystemExit(proc.returncode or 1)
    return reply["result"]


def run(args):
    workspace = args.workspace.resolve()

    def request(action, target="baseline", approved=None, **parameters):
        packet = dict(protocol="1.0", request_id=uuid4().hex, branch="main",
                      workspace=str(workspace), targets=[target],
                      operation="game.research." + action, parameters=parameters)
        return cli("execute", "--stdin", packet=packet, approved=approved)

    if args.action == "plan":
        if workspace.exists() or workspace.is_relative_to(ROOT):
            raise ValueError("Choose a new workspace outside the kit")
        content = args.candidate.read_text(encoding="utf8")
        cli("workspace", "init", "steering", "--path", str(workspace))
        source = request("source", modules=MODULES, paths=[SOURCE])
        row, = source["files"]
        if not row["editable"] or row["path"] != SOURCE or content == row["content"]:
            raise ValueError("Expected a change to the editable clearance scorer")
        patch = request("patch", modules=MODULES, source_digest=source["source_digest"],
                        changes=[dict(path=SOURCE, action="replace", old_digest=row["digest"], content=content)])
        plan = request("plan", source_digest=source["source_digest"], patch_id=patch["patch_id"],
                       hypothesis=args.hypothesis, counterexamples=["stationary van"],
                       suite_id="npc_clearance_v1", gates={"pairs": 2},
                       budget=dict(max_wall_seconds=1800, max_storage_bytes=2**31,
                                   max_cases=8, max_ticks_per_case=12))
        return dict(workspace=str(workspace), research_plan_id=plan["research_plan_id"],
                    baseline_source_digest=source["source_digest"], diff=patch["diff"],
                    candidate_source_digest=patch["candidate_source_digest"],
                    affected_tests=plan["affected_tests"])
    if args.action == "build":
        result = request("build", args.plan, approved=args.approved)
        return {k: result[k] for k in ("build_id", "research_plan_id", "source_digest", "sha256")}
    return request("validate", args.build, research_plan_id=args.plan, approved=args.approved)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("plan", "build", "validate"):
        sub = commands.add_parser(action, allow_abbrev=False)
        sub.add_argument("workspace", type=Path)
        if action == "plan":
            sub.add_argument("--candidate", type=Path, default=Path(__file__).with_name("clearance.cpp"))
            sub.add_argument("--hypothesis", default="Lower the clearance penalty while retaining collision rejection")
        else:
            sub.add_argument("--plan", required=True)
            sub.add_argument("--approved", required=True)
            if action == "validate":
                sub.add_argument("--build", required=True)
    try:
        print(json.dumps({"success": True, "result": run(parser.parse_args())}, indent=2))
    except (OSError, ValueError, RuntimeError) as error:
        print(json.dumps({"success": False, "error": {"message": str(error)}}))
        raise SystemExit(1)
