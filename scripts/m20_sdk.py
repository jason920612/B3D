"""A03 evidence collector for a local release index or installed SDK directory."""

import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def unpack(index_path, expected, output, windows):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from b3d import m20_archive as arc

    index = json.loads(index_path.read_bytes())
    release_id = index.pop("release_id")
    require(arc._digest(arc._json(index).rstrip(b"\n")) == release_id == expected,
            "Supply the approved local test index digest via --release-id")
    system = "windows-x64" if windows else "linux-x64"
    packages = [p for p in index["packages"] if p["platform"] == system and p["product"] == "sdk"]
    require(len(packages) == 1, "Expected one SDK package for current platform")
    package = packages[0]
    arc._validate_name(package["filename"])
    archive = index_path.parent / package["filename"]
    root = output / "原生 SDK"
    root.mkdir()
    local_archive = output / archive.name
    shutil.copyfile(archive, local_archive)
    arc.verify(local_archive, package)
    for name, mode, stream, size in arc._members(local_archive, system):
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        with path.open("xb") as dest:
            shutil.copyfileobj(stream, dest)
        require(path.stat().st_size == size, "Incomplete SDK extraction")
        path.chmod(mode)
    return root, {"package": package, "index_scope": index.get("scope")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sdk", type=Path, help="index.json or installed SDK directory")
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--release-id")
    args = parser.parse_args()
    root = args.sdk.resolve(strict=True)
    output = args.evidence.resolve()
    require(not output.is_relative_to(root), "Keep evidence outside the SDK")
    output.mkdir(parents=True, exist_ok=False)
    windows = sys.platform == "win32"
    provenance = {}
    if root.is_file():
        root, provenance = unpack(root, args.release_id, output, windows)
    else:
        require(not args.release_id, "Release evidence requires an index file")
    exe = root / ("b3d-sdk.exe" if windows else "b3d-sdk")
    report = {
        **provenance,
        "case": "M20-A03", "release_id": args.release_id,
        "scope": "local_toolchain", "clean_machine": False,
        "platform": platform.platform(), "machine": platform.machine(),
        "sdk_sha256": sha(exe), "commands": [], "passed": False,
    }

    def run(*params, rc=0):
        command = [str(exe), *map(str, params), "--json"]
        proc = subprocess.run(command, cwd=output, capture_output=True, timeout=1800)
        name = f"{len(report['commands']):02d}-{params[0]}"
        (output / f"{name}.log").write_bytes(proc.stderr)
        (output / f"{name}.json").write_bytes(proc.stdout)
        report["commands"].append({"argv": command, "exit": proc.returncode, "log": name})
        require(proc.returncode == rc, f"{name} failed, see {output}")
        result = json.loads(proc.stdout)
        require(result["ok"] == (rc == 0), f"Wrong status in {name}")
        return result

    try:
        caps = run("capabilities")
        require(caps["role"] == "sdk" and caps["abi"] == 1, "Wrong SDK")
        require("run" in run("schema")["commands"], "Missing command")
        run("doctor")
        source = output / "範例 copy"
        shutil.copytree(root / "example", source)
        build = output / "獨立 build"
        run("build", build, source)
        suffix = ".dll" if windows else ".so"
        good = build / ("counter" + suffix)
        bad = build / ("incompatible" + suffix)
        a, b = sha(good), sha(bad)
        report["modules"] = {good.name: a, bad.name: b}
        require(run("inspect", good, a)["active"]["actual_major"] == 1, "Wrong major")
        require(run("run", good, a)["saved"] == 44, "Wrong saved value")
        rejected = run("run", good, a, bad, b, rc=1)["error"]
        active = rejected["details"]
        mismatch = active["candidate_error"]
        require(mismatch["stage"] == "abi" and mismatch["details"]["actual_major"] == 2
                and mismatch["details"]["status"] == 2, "Wrong ABI accepted")
        require((active["before"], active["after"], active["saved"]) == (42, 44, 44)
                and active["active"]["sha256"] == a, "Active module lost")
        require(run("inspect", bad, a, rc=1)["error"]["stage"] == "sha256", "Digest ignored")
        require(run("run", good, a)["saved"] == 44, "Recovery failed")
        report["passed"] = True
    finally:
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                             encoding="utf-8")
    print(output / "report.json")


if __name__ == "__main__":
    main()
