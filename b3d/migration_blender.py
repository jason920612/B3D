"""P13 原生檔預檢與另存。來源不寫入；通過目標重開驗證才公開新檔。"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from . import B3DError, engine


_PROBE = Path(__file__).resolve().with_name("migration_probe.py")
_ROAD = "GeometryNodeB3DRoad"


def _info(value):
    if not value:
        raise B3DError("MISSING_DEPENDENCY", "缺少鎖定引擎，無法確認原始節點與場景相容性。")
    info = value if isinstance(value, dict) else {"path": str(value)}
    path = Path(info.get("path") or "").resolve()
    if not path.is_file():
        raise B3DError("MISSING_DEPENDENCY", "找不到引擎。", {"path": str(path)})
    if not info.get("build_id"):
        info = dict(info, build_id="sha256:" + engine._digest(path))
    return dict(info, path=str(path))


def _probe(info, action, **fields):
    engine.verify(info)
    keys = {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE",
            "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "LANG", "LC_ALL"}
    env = {k: v for k, v in os.environ.items() if k.upper() in keys}
    with tempfile.TemporaryDirectory() as tmp:
        for key in ("BLENDER_USER_RESOURCES", "TEMP", "TMP", "TMPDIR", "USERPROFILE",
                    "APPDATA", "LOCALAPPDATA", "HOME"):
            env[key] = tmp
        cfg, out = Path(tmp) / "probe.json", Path(tmp) / "result.json"
        cfg.write_text(json.dumps(dict(action=action, **fields)), encoding="utf-8")
        cmd = [info["path"], "--background", "--factory-startup", "--disable-autoexec",
               "--threads", str(engine._threads()), "--python-exit-code", "1",
               *engine.bootstrap(info), "--python", str(_PROBE), "--", str(cfg), str(out)]
        try:
            proc = subprocess.run(cmd, cwd=tmp, env=env, creationflags=engine._FLAGS, timeout=300,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        except subprocess.TimeoutExpired as exc:
            raise B3DError("WAIT_TIMEOUT", "Blender 搬移檢查逾時。", {"phase": action}) from exc
        if proc.returncode or not out.is_file():
            raise B3DError("EXECUTION_FAILED", "Blender 搬移檢查失敗。",
                           {"phase": action, "log": proc.stdout[-2048:].decode("utf-8", "replace")})
        return dict(json.loads(out.read_text(encoding="utf-8")), build_id=info["build_id"])


def preflight(blend, source_exe, target_exe):
    blend = Path(blend).resolve()
    if not blend.is_file():
        raise B3DError("MISSING_DEPENDENCY", "缺少來源場景。", {"path": str(blend)})
    src, dst = _info(source_exe), _info(target_exe)
    digest = engine._digest(blend)
    source = _probe(src, "inspect", blend=str(blend))
    target = _probe(dst, "capabilities", nodes=source["nodes"], renderer=source["renderer"])
    missing = sorted(set(source["nodes"]) - set(target["nodes"]))
    blocked = bool(source["files"]) or not target["supports_renderer"]
    can_bake = missing == [_ROAD] and bool(source["road_objects"]) and not blocked
    losses = []
    if can_bake:
        losses.append("道路將轉為固定網格，副本不能再調整車道數、寬度和長度。")
    elif missing:
        losses.append("目標不支援部分節點，無安全的自動轉換方式。")
    if source["files"]:
        losses.append("場景引用未打包的外部檔案。請先在來源引擎打包依賴。")
    if not target["supports_renderer"]:
        losses.append(f"目標引擎缺少來源場景使用的渲染器 {source['renderer']}。")
    return dict(compatible=not missing and not blocked, can_bake=can_bake, missing_nodes=missing,
                missing_files=source["missing_files"], external_files=source["files"], losses=losses,
                source=source, target=target, source_sha256=digest)


def _verify(before, after, baked):
    for key in ("frame", "start", "end", "fps", "camera", "unit", "scale", "renderer"):
        if before[key] != after[key]:
            raise B3DError("INCOMPATIBLE_ENGINE", "場景時間、相機、單位或渲染器改變。", {"field": key})
    if after["files"] or (baked and _ROAD in after["nodes"]):
        raise B3DError("INCOMPATIBLE_ENGINE", "轉換後仍需要外部依賴。")
    if any(name not in after["provenance"] for name in baked):
        raise B3DError("INCOMPATIBLE_ENGINE", "烘焙來源紀錄遺失。")
    if len(before["objects"]) != len(after["objects"]):
        raise B3DError("INCOMPATIBLE_ENGINE", "轉換前後物件數不同。")
    for old, new in zip(before["objects"], after["objects"]):
        for key in old:
            if key in ("area", "dimensions", "matrix"):
                a = [old[key]] if key == "area" else old[key]
                b = [new[key]] if key == "area" else new[key]
                ok = all(math.isclose(x, y, abs_tol=1e-5, rel_tol=1e-6) for x, y in zip(a, b))
            else:
                ok = old[key] == new.get(key)
            if not ok:
                raise B3DError("INCOMPATIBLE_ENGINE", "目標引擎重開後物件內容改變。",
                               {"object": old["name"], "field": key})


def convert(blend, source_exe, target_exe, output, *, allow_bake=False, plan=None):
    blend, dest = Path(blend).resolve(), Path(output).absolute()
    if dest.suffix.lower() != ".blend" or dest.exists() or dest.is_symlink():
        raise B3DError("REVISION_CONFLICT", "請指定未使用的 .blend 目的檔。")
    src, dst = _info(source_exe), _info(target_exe)
    plan = plan or preflight(blend, src, dst)
    if (plan["source"]["build_id"] != src["build_id"] or plan["target"]["build_id"] != dst["build_id"]
            or plan["source_sha256"] != engine._digest(blend)):
        raise B3DError("REVISION_CONFLICT", "來源或引擎已改變，請重新執行預檢。")
    if ((plan["can_bake"] and allow_bake is not True)
            or (not plan["compatible"] and not plan["can_bake"])):
        raise B3DError("INCOMPATIBLE_ENGINE", "無法無損搬移，未發布任何檔案。", plan)
    dest.parent.mkdir(parents=True, exist_ok=True)
    provenance = dict(source_sha256=plan["source_sha256"], source_engine=src["build_id"],
                      target_engine=dst["build_id"])
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / "output.blend"
        baked = []
        if plan["can_bake"]:
            baked = _probe(src, "bake", blend=str(blend), output=str(staged),
                           provenance=provenance)["baked"]
        else:
            shutil.copyfile(blend, staged)
        engine._check_output(staged)
        verified = _probe(dst, "inspect", blend=str(staged))
        _verify(plan["source"], verified, baked)
        digest = engine._digest(staged)
        if engine._digest(blend) != plan["source_sha256"] or (not baked and digest != plan["source_sha256"]):
            raise B3DError("REVISION_CONFLICT", "搬移期間來源內容已改變。")
        try:
            if os.name == "nt":
                os.rename(staged, dest)  # Windows 禁止替換既有檔案
            else:
                os.link(staged, dest)
        except FileExistsError as exc:
            raise B3DError("REVISION_CONFLICT", "目的檔已建立，不予覆蓋。") from exc
    return dict(output=str(dest), output_sha256=digest, baked=baked, verified=verified, **provenance)
