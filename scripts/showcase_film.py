"""在隔離目錄執行 Blender，不變更來源或使用者偏好。"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def render(blend: Path, out: Path, *, draft=False) -> dict:
    blend, out = Path(blend).resolve(strict=True), Path(out).resolve()
    script = Path(__file__).resolve().with_name("showcase_render.py")
    executable = os.environ.get("B3D_BLENDER") or script.parents[1] / ".runtime" / "blender" / "blender.exe"
    if not Path(executable).is_file():
        raise FileNotFoundError(executable)
    out.mkdir(parents=True, exist_ok=True)
    names = {"preview": "preview.png"}
    if not draft:
        names.update(blend="showcase.blend", video="motion.mp4")
    for name in names.values():
        if (out / name).exists():
            raise FileExistsError(out / name)
    with tempfile.TemporaryDirectory(dir=out) as folder:
        stage = Path(folder)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "BLENDER_"))}
        env.update(TEMP=folder, TMP=folder, TMPDIR=folder, BLENDER_USER_RESOURCES=folder)
        cmd = [Path(executable).resolve(), "-b", "--factory-startup", "--disable-autoexec",
               blend, "-t", "8", "--python-exit-code", "1", "--python", script,
               "--", stage, "draft" if draft else "film"]
        proc = subprocess.run(cmd, cwd=stage, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=1800)
        meta = stage / "render.json"
        if proc.returncode or not meta.exists():
            raise RuntimeError(proc.stdout[-3200:].decode("utf8", "replace"))
        report = json.loads(meta.read_text("utf8"))
        for name in names.values():
            if (stage / name).stat().st_size < 128:
                raise ValueError(f"檔案不完整：{name}")
        for key, name in names.items():
            with (stage / name).open("rb") as src, (out / name).open("xb") as dst:
                shutil.copyfileobj(src, dst)
            report[key] = str(out / name)
        return report
