"""Exercise an unpacked Jetty launcher outside its installation directory."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def check(condition, evidence):
    if not condition:
        raise ValueError(evidence)


def exercise(app, cwd):
    def call(*args, data=b"", code=0):
        result = subprocess.run([app, *args, "--json"], input=data, cwd=cwd,
                                capture_output=True, timeout=60)
        check(result.returncode == code and not result.stderr,
              (result.returncode, result.stdout[:512], result.stderr[:512]))
        return [json.loads(line) for line in result.stdout.decode("utf-8").splitlines()]

    # Resolve the package from the launcher, never from the caller's Python path.
    (cwd / "b3d.py").write_text("raise RuntimeError('wrong module')\n", encoding="utf-8")
    name = '港區 "甲" & 水岸 🧭'
    workspace = "多世界 測試"
    path = workspace + ("\\" if sys.platform == "win32" else "/")
    created, = call("workspace", "init", name, "--workspace", path)
    check((cwd / workspace).is_dir() and created["success"], created)
    check(name == created["result"]["name"], created)
    listed, = call("world", "list", "--workspace", workspace)
    check(listed["success"] and listed["result"]["revision"] == created["result"]["revision"], listed)
    packet = {"protocol": "1.0", "request_id": "worlds-1", "operation": "world.list",
              "workspace": workspace, "parameters": {}}
    data = json.dumps(packet, ensure_ascii=False).encode("utf-8")
    read, = call("execute", "--stdin", data=data)
    check(read["request_id"] == packet["request_id"] and read["result"] == listed["result"], read)
    bad, = call("execute", "--stdin", data=b"{", code=2)
    check(bad["error"]["code"] == "INVALID_ARGUMENT", bad)
    invalid, valid = call("execute", "--stream", data=b"{\n" + data + b"\n", code=8)
    check(invalid["error"]["details"]["line"] == 1 and valid == read, (invalid, valid))
    schema, = call("schema", "game.crowd.steer")
    check("steer_module_sha256" in json.dumps(schema["result"]), schema)
    print(json.dumps({"platform": sys.platform, "relative_workspace": True,
                      "unicode_argv": True, "stdin": True, "stream": True,
                      "codes": [0, 2, 8], "jetty_schema": True}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("launcher", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="Jetty 呼叫端 ") as tmp:
        exercise(args.launcher.resolve(strict=True), Path(tmp))
