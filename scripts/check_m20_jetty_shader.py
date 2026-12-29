"""Check Jetty's relocated shader compiler on a private copy of a trusted editor."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from uuid import uuid4


def check(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inspect_configuration(folder):
    cache = (folder / "CMakeCache.txt").read_text(encoding="utf8").splitlines()
    check("B3D_PORTABLE_RELEASE:BOOL=OFF" in cache, "expected a nonportable configuration")
    python, = [s.split("=", 1)[1] for s in cache if s.startswith("_Python3_EXECUTABLE:INTERNAL=")]
    check(Path(python).is_absolute(), "expected an absolute interpreter path")
    commands = json.loads((folder / "compile_commands.json").read_bytes())
    definitions = [row for row in commands if "B3D_SHADER_PYTHON=" in row["command"]]
    check(len(definitions) == 1 and Path(definitions[0]["file"]).name == "shader.cpp",
          "unexpected interpreter definition scope")
    check(f'-DB3D_SHADER_PYTHON="{python}"' in definitions[0]["command"].replace(chr(92) + '"', '"'),
          "configured interpreter mismatch")
    return dict(configuration="nonportable", source="render/shader.cpp",
                matches_configured_absolute_path=True, check="compile_commands_only")


def exercise(editor, temp):
    copy = temp / "獨立 編輯器"
    shutil.copytree(editor, copy)
    python = copy / "python/python.exe"
    exe = copy / ".runtime/game/build/b3d-game.exe"
    shaders = exe.parent / "shaders"
    builder = shaders / "build.py"
    pins = {file.relative_to(copy).as_posix(): sha(file) for file in (python, exe, builder)}
    baseline = (shaders / "baseline.hlsl").read_text(encoding="utf8")
    source = baseline.replace("base * intensity", "base * intensity * 0.5")
    check(source != baseline, "expected M7 shader template")
    digest = hashlib.sha256(source.encode()).hexdigest()
    # System Python remains on the inherited PATH for the missing-runtime test.
    check(shutil.which("python.exe"), "a fallback interpreter must be on PATH for this check")

    def build(root):
        root.mkdir()
        packet = dict(protocol="1.0", request_id=uuid4().hex, operation="game.shader.build",
                      workspace=str(root), branch="main",
                      parameters=dict(source=source, source_digest=digest, entries=["VSMain", "PSMain"],
                                      backends=["d3d12", "vulkan"], activate=False, defines={}))
        proc = subprocess.run([exe, "--root", root], cwd=temp, input=json.dumps(packet).encode() + b"\n",
                              timeout=60, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        reply = json.loads(proc.stdout)
        check(reply["request_id"] == packet["request_id"] and reply["success"] == (proc.returncode == 0),
              "invalid response")
        return reply

    missing = temp / "missing"
    original = python.rename(python.with_suffix(".disabled"))
    try:
        rejected = build(missing)
    finally:
        original.rename(python)
    error = rejected.get("error", {})
    check(error.get("code") == "CAPABILITY_UNAVAILABLE" and error.get("details", {}).get("win32") == 2,
          rejected)
    check(not list(missing.rglob("manifest.json")) and not (missing / "render/shaders/active").exists(),
          "unexpected output without packaged Python")
    root = temp / "驗收 任務"
    reply = build(root)
    check(reply["success"], reply)
    result = reply["result"]
    manifest = result["manifest"]
    path = root / "render/shaders" / manifest["shader_digest"] / "manifest.json"
    check(json.loads(path.read_bytes()) == manifest and manifest["source_digest"] == digest
          and manifest["builder_digest"] == sha(builder) and not result["activated"]
          and not (root / "render/shaders/active").exists(), "incorrect candidate")
    outputs = manifest["outputs"]
    check(set(outputs) == {"vs.dxil", "ps.dxil", "vs.spv", "ps.spv"}, "missing output")
    for name, item in outputs.items():
        check(item["validator"] and sha(path.with_name(name)) == item["sha256"], name)
    check(all(sha(editor / key) == sha(copy / key) == expected for key, expected in pins.items()),
          "host, interpreter or builder changed")
    return dict(platform="windows-x64", relocated=True, pins=pins, source_digest=digest,
                shader_digest=manifest["shader_digest"], tools=manifest["tools"], activated=False,
                outputs={name: {k: item[k] for k in ("sha256", "validator")} for name, item in outputs.items()},
                missing_interpreter=dict(code=error["code"], win32=2, published=False, python_on_path=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--editor", type=Path, required=True)
    parser.add_argument("--nonportable", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    check(os.name == "nt" and "VULKAN_SDK" in os.environ, "Windows with configured Vulkan SDK required")
    check(not args.output.exists(), "choose a new output path")
    config = inspect_configuration(args.nonportable)
    folder = tempfile.TemporaryDirectory(prefix="jetty-")
    try:
        result = exercise(args.editor.resolve(strict=True), Path(folder.name))
    finally:
        # Windows retains the copied executable while each CLI host idles for 5 s.
        deadline = time.monotonic() + 15
        while True:
            try:
                folder.cleanup()
                break
            except PermissionError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(.5)
    result["development"] = config
    with args.output.open("x", encoding="utf8", newline="\n") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(sha(args.output))
