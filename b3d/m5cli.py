"""本機診斷只讀取自己的發行清單，不以目前目錄推測安裝位置。"""
import hashlib
import json
from pathlib import Path
import re
import sys

from . import __version__, B3DError


ROOT = Path(__file__).resolve().parents[1]


def _issue(code, message, **details):
    return {"code": code, "message": message, "details": details}


def _inventory(manifest):
    if (not isinstance(manifest, dict) or manifest.get("format_version") != 1
            or manifest.get("product") != "B3D" or manifest.get("edition") not in ("core", "full")
            or not isinstance(manifest.get("files"), list) or not manifest["files"]):
        raise ValueError("發行清單格式不符")
    paths = {}
    for row in manifest["files"]:
        name = row["path"]
        if (not isinstance(name, str) or "\\" in name or ":" in name
                or any(p in ("", ".", "..") for p in name.split("/"))
                or name.casefold() in paths or type(row["size"]) is not int or row["size"] < 0
                or not re.fullmatch("[0-9a-f]{64}", row["sha256"])):
            raise ValueError("發行清單的路徑、大小或摘要不符")
        paths[name.casefold()] = row
    return paths


def _package(root, verify):
    path = root / "manifest.json"
    package = {"root": str(root), "edition": "source", "manifest": None,
               "verified": None, "checked": 0}
    issues = []
    if not path.is_file():
        if (root / "b3d.exe").exists() or (root / ".runtime/python/python.exe").exists() or verify:
            issues.append(_issue("MANIFEST_MISSING", "找不到發行清單，請使用完整發行目錄。"))
        return package, issues
    package.update(edition="unknown", manifest=str(path))
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        paths = _inventory(data)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        issues.append(_issue("INVALID_MANIFEST", "無法讀取發行清單。", reason=str(exc)))
        return package, issues
    package.update(edition=data["edition"], version=data.get("version"),
                   preview=data.get("preview", False), files=len(paths))
    if package["version"] != __version__:
        issues.append(_issue("VERSION_MISMATCH", "CLI 版本與發行清單不符。"))
    required = {"b3d.exe", ".runtime/python/python.exe", "b3d/cli.py"}
    if data["edition"] == "full":
        required.add(".runtime/blender/blender.exe")
    for name in sorted(required - paths.keys()):
        issues.append(_issue("MISSING_ENTRY", "發行清單缺少必要項目。", path=name))
    for key, row in paths.items():
        if not verify and key not in required:
            continue
        file = root / row["path"]
        package["checked"] += 1
        try:
            if not file.resolve().is_relative_to(root):
                raise ValueError("路徑超出發行目錄")
            if file.stat().st_size != row["size"] or not file.is_file():
                raise ValueError("檔案大小或類型不符")
            if verify:
                with file.open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != row["sha256"]:
                        raise ValueError("SHA-256 不符")
        except (ValueError, OSError, RuntimeError) as exc:
            issues.append(_issue("PACKAGE_FILE_ERROR", "發行檔案缺失或不符。", path=row["path"], reason=str(exc)))
    if verify:
        package["verified"] = not issues
    return package, issues


def dispatch(root, request):
    result = {"version": __version__, "protocol": "1.0"}
    if request["operation"] == "version":
        return result
    from . import engine_install
    params = request["parameters"]
    package, issues = _package(ROOT, params.get("verify", False))
    actions = []
    if issues:
        actions.append("從原始發行包重新解壓縮至新目錄，再使用 b3d doctor --verify。")
        engine = {"available": False, "skipped": True}
    else:
        try:
            engine = engine_install.dispatch(root, {
                **request, "operation": "engine.doctor",
                "parameters": {key: params[key] for key in ("engine",) if key in params},
            })
        except B3DError as exc:
            engine = {"available": False, "issues": [
                {"code": exc.code, "message": str(exc), "details": exc.details}
            ]}
        issues.extend(engine.get("issues", []))
        actions.extend(engine.get("actions", []))
        if not engine.get("available") and not actions:
            actions.append("以 B3D_BLENDER 指定 Blender 執行檔，再執行 b3d doctor。")
    executable = Path(sys.executable).resolve()
    launcher = ROOT / "b3d.exe"
    result.update(edition=package["edition"], package=package,
                  executable=str(launcher if launcher.is_file() else Path(__file__).with_name("__main__.py")),
                  python={"version": sys.version.split()[0], "path": str(executable),
                          "embedded": executable.is_relative_to(ROOT / ".runtime/python")},
                  workspace=str(root), engine=engine, issues=issues, actions=actions,
                  ok=not issues and bool(engine.get("available")))
    return result


def format_report(report):
    package, python, engine = report["package"], report["python"], report["engine"]
    check = {None: "未比對摘要", True: "檔案摘要一致", False: "檔案驗證失敗"}[package["verified"]]
    lines = [
        f"B3D {report['version']}  {report['edition']}  {'可用' if report['ok'] else '需處理'}",
        f"安裝目錄  {package['root']}",
        f"執行入口  {report['executable']}",
        f"發行清單  {check}，檢查 {package['checked']} 項",
        f"Python {python['version']}  {python['path']}",
        f"工作空間  {report['workspace']}",
        f"Blender {engine.get('version') or '未確認'}  {engine.get('origin') or ''}  {engine.get('path') or ''}",
    ]
    for issue in report["issues"]:
        lines.append(f"[{issue['code']}] {issue['message']} {issue.get('details', {}).get('path', '')}".rstrip())
    return "\n".join([*lines, *report["actions"]])
