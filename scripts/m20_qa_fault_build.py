"""從 M20 建置快照獨立建置中斷測試工具。正式版完成後加 --verify-production 複核。"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess

from m20_native_support import PORTABLE_BASELINES, check, digest, portable_flags, read, save, suffix


SYSTEM = "windows" if os.name == "nt" else "linux"
EXE = "b3d-install" + suffix(SYSTEM)


def snapshot(root):
    path = root / "snapshot.json"
    pin = digest(path)
    check(read(root / "profile.json")["snapshot_sha256"] == pin, "profile snapshot mismatch")
    source = root / "source"
    tree = {p.relative_to(source).as_posix(): digest(p)
            for p in (source / "game").rglob("*") if p.is_file() and "__pycache__" not in p.parts}
    expected = {key: value for key, value in read(path).items() if key.startswith("game/")}
    check(tree == expected and "game/release/install/install.cpp" in tree, "source snapshot mismatch")
    return pin


def configuration(folder, source, fault):
    cache, ninja = folder / "CMakeCache.txt", folder / "build.ninja"
    values = {}
    for line in cache.read_text(encoding="utf8").splitlines():
        if line and not line.startswith(("#", "//")) and "=" in line:
            key, value = line.split("=", 1)
            values[key.split(":")[0]] = value
    check(values["CMAKE_GENERATOR"] == "Ninja" and values["CMAKE_BUILD_TYPE"] == "Release"
          and values["B3D_INSTALL_FAULT_TEST"] == ("ON" if fault else "OFF"), "configuration")
    check(Path(values["CMAKE_HOME_DIRECTORY"]).resolve() == source, "unexpected source tree")
    compiler = Path(values["CMAKE_CXX_COMPILER"])
    if SYSTEM == "windows":
        check(compiler.name.lower() == "cl.exe" and "2022" in compiler.parts, "expected VS 2022 cl")
    else:
        check(compiler.name.startswith("clang++"), "expected clang++")
    rules = ninja.read_text(encoding="utf8").replace("$:", ":").replace("$ ", " ").replace("\\", "/")
    sources = [source / "install.cpp", source.parents[1] /
               ("src" if SYSTEM == "windows" else "linux") / "platform.cpp"]
    for src in sources:
        check(any(line.startswith("build ") and "b3d-install.dir/" in line and
                  src.as_posix() in line for line in rules.splitlines()), str(src))
    check(("-DB3D_INSTALL_FAULT_TEST" in rules) == fault, "fault define")
    if SYSTEM == "windows" and read(source.parents[3]/"profile.json").get("previous") in PORTABLE_BASELINES:
        portable_flags(folder, source.parents[1], installer=True)
    return dict(cache_sha256=digest(cache), ninja_sha256=digest(ninja)), str(compiler)


def build(source, output, pin):
    compiler = shutil.which("cl") if SYSTEM == "windows" else "clang++"
    check(compiler, "請先執行 ./scripts/build_m6.ps1 -EnvironmentOnly")
    output.mkdir(parents=True, exist_ok=False)
    commands = [
        ["cmake", "-S", str(source), "-B", str(output), "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
         f"-DCMAKE_CXX_COMPILER={compiler}", "-DB3D_INSTALL_FAULT_TEST=ON"],
        ["cmake", "--build", str(output), "--parallel", "2", "--target", "b3d-install"],
        [str(output / EXE), "capabilities"],
    ]
    for label, command in zip(("configure", "build", "capabilities"), commands):
        with (output / (label + ".log")).open("xb") as log:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True)
    config, compiler = configuration(output, source, True)
    cap = read(output / "capabilities.log")
    check(cap["platform"] == SYSTEM + "-x64" and cap["role"] == "installer"
          and cap["protocol"] == "1.0" and cap["test_build"] is True and cap["remove_recovery"],
          "fault installer capabilities")
    check(snapshot(source.parents[3]) == pin, "source changed during build")
    report = dict(snapshot_sha256=pin, configuration=config, compiler=compiler, commands=commands,
                  capabilities=cap, sha256=digest(output / EXE))
    save(output / "report.json", report)
    return report


def verify(source, production, output, pin):
    report = read(output / "report.json")
    support_path = production.parent / (SYSTEM + "-support.json")
    support = read(support_path)
    check(report["snapshot_sha256"] == support["snapshot_sha256"] == pin, "production snapshot")
    test_config, test_compiler = configuration(output, source, True)
    config, compiler = configuration(production, source, False)
    check(test_config == report["configuration"] and config == support["configuration"]["install"],
          "configuration changed")
    check(compiler == test_compiler == report["compiler"], "compiler mismatch")
    check(digest(output / EXE) == report["sha256"] != support["installer_sha256"] ==
          digest(production / EXE), "installer identity mismatch")
    check(support["installer"]["test_build"] is False and report["capabilities"] ==
          read(output / "capabilities.log") == dict(support["installer"], test_build=True),
          "capabilities differ beyond test_build")
    result = dict(passed=True, snapshot_sha256=pin, production_configuration=config,
                  support_sha256=digest(support_path), report_sha256=digest(output / "report.json"),
                  production_sha256=support["installer_sha256"], fault_sha256=report["sha256"])
    destination = output / "production.json"
    if destination.exists():
        check(read(destination) == result, "prior production verification differs")
    else:
        save(destination, result)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("install_build", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--verify-production", action="store_true")
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    root = source.parents[3]
    production = args.install_build.resolve()
    output = args.output.resolve()
    check(source == root / "source/game/release/install", "expected isolated installer source")
    check(production == root / (SYSTEM + "-install"), "expected native support directory")
    check(not output.is_relative_to(root), "keep the test build outside the production tree")
    pin = snapshot(root)
    if args.verify_production:
        report = verify(source, production, output, pin)
    else:
        report = build(source, output, pin)
    print(output / EXE, report["sha256"])


if __name__ == "__main__":
    main()
