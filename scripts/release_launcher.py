"""以 Visual Studio 2022 的 x64 C++ 工具建置可攜式 B3D 啟動器。"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".runtime" / "m5" / "launcher"
CMD = b'@echo off\r\nsetlocal DisableDelayedExpansion\r\n"%~dp0b3d.exe" %*\r\nexit /b %errorlevel%\r\n'


def vcvars64() -> Path:
    if os.getenv("B3D_VCVARS"):
        return Path(os.environ["B3D_VCVARS"]).resolve(strict=True)
    base = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio"
    vswhere = base / "Installer" / "vswhere.exe"
    found = subprocess.check_output(
        [str(vswhere), "-latest", "-products", "*", "-version", "[17.0,18.0)",
         "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
         "-property", "installationPath", "-utf8"],
        encoding="utf-8-sig",
    ).strip()
    if not found:
        raise RuntimeError("找不到 Visual Studio 2022 C++ x64 工具，請設定 B3D_VCVARS")
    return (Path(found) / "VC" / "Auxiliary" / "Build" / "vcvars64.bat").resolve(strict=True)


def build(output: Path = OUT) -> Path:
    if os.name != "nt":
        raise RuntimeError("需要 Windows x64 建置環境")
    env = os.environ.copy()
    env["B3D_VCVARS"] = str(vcvars64())
    for key in ("CL", "_CL_", "LINK", "_LINK_"):
        env.pop(key, None)
    with tempfile.TemporaryDirectory(prefix="b3d-launcher-") as tmp:
        cwd = Path(tmp)
        shutil.copyfile(Path(__file__).with_suffix(".cpp"), cwd / "launcher.cpp")
        (cwd / "build.cmd").write_bytes(
            b'@echo off\r\ncall "%B3D_VCVARS%" >nul || exit /b 1\r\n'
            b'cl /nologo /W4 /WX /std:c++17 /O1 /EHsc /MT /Brepro /utf-8 launcher.cpp '
            b'/Fe:b3d.exe /link /INCREMENTAL:NO /Brepro /MACHINE:X64 /SUBSYSTEM:CONSOLE\r\n'
            b'exit /b %errorlevel%\r\n'
        )
        subprocess.run(
            [os.environ["ComSpec"], "/d", "/c", "build.cmd"], cwd=cwd, env=env,
            check=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        output.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cwd / "b3d.exe", output / "b3d.exe")
        (output / "b3d.cmd").write_bytes(CMD)
    return output


if __name__ == "__main__":
    print(build())
