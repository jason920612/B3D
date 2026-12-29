"""Immutable source trees for local engine and extension builds."""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import tempfile
from contextlib import closing
from pathlib import Path, PureWindowsPath

from . import B3DError, engine, store


_RUNTIME = Path(__file__).resolve().parents[1] / ".runtime" / "m4"
_DEPENDENCIES = {"lib/windows_x64", "lib/windows_arm64", "lib/linux_x64",
                 "lib/macos_arm64", "lib/macos_x64"}
_TEXT_LIMIT = 8 * 1024 * 1024
# Verified independently from the 4.5.18 source tarball and Windows x64 portable binary.
_SOURCE_4518 = "sha256:85c7cb4b0f66f3b48e3e107c20f669059102c5d2e7ad633b82fecb095e62bb18"
_BUILD_4518 = "sha256:8959b9801e03f57181df777b851119c82259820bc765e43754bffb0468b4254f"


def _bad(message, **details):
    raise B3DError("INVALID_ARGUMENT", message, details)


def _name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", value):
        _bad("來源分支名稱只允許英數、底線、點與連字號，最長 64 字元。")
    return value


def _check_file(path):
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
            or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))):
        _bad("來源樹不接受符號連結、重新解析點或特殊檔案。", path=str(path))
    return info


def _files(root, importing=False):
    def walk(folder, prefix):
        with os.scandir(folder) as entries:
            for entry in sorted(entries, key=lambda e: e.name):
                rel = prefix + entry.name
                if entry.name.lower() in (".git", ".b3d") or rel.lower() in _DEPENDENCIES:
                    if importing:
                        continue
                    _bad("來源修訂不可加入保留路徑。", path=rel)
                item = Path(entry.path)
                info = _check_file(item)
                if stat.S_ISDIR(info.st_mode):
                    yield from walk(item, rel + "/")
                else:
                    yield rel, item
    _check_file(root)
    yield from walk(root, "")


def _manifest(root, importing=False, copy_to=None):
    hashes = {}
    for rel, file in _files(root, importing):
        if copy_to is not None:
            dest = copy_to / rel
            dest.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(file, dest)
            shutil.copymode(file, dest)
            file = dest
        with file.open("rb") as data:
            hashes[rel] = hashlib.file_digest(data, "sha256").hexdigest()
    if not hashes:
        _bad("來源樹沒有可用檔案。", path=str(root))
    payload = json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()
    return "sha256:" + hashlib.sha256(payload).hexdigest(), hashes


def verify(source: dict) -> None:
    try:
        actual, _ = _manifest(Path(source["path"]), source.get("name") == "official")
    except (OSError, B3DError) as exc:
        raise B3DError("REVISION_CONFLICT", "來源快照無法驗證。", {"reason": str(exc)}) from exc
    if source["source_digest"] != actual:
        raise B3DError("REVISION_CONFLICT", "已保存的來源快照被修改。",
                       {"expected": source["source_digest"], "actual": actual})


def _directory(root):
    return Path(root).resolve() / ".b3d" / "forge" / "sources"


def _connect(root):
    folder = _directory(root)
    folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(folder / "index.sqlite3", timeout=15, isolation_level=None)
    db.execute("""CREATE TABLE IF NOT EXISTS source_log (
        seq INTEGER PRIMARY KEY, name TEXT NOT NULL, digest TEXT NOT NULL, metadata TEXT NOT NULL
    )""")
    return db


def _lookup(db, name, digest=None):
    row = db.execute("""SELECT metadata FROM source_log WHERE name=?
                       AND (? IS NULL OR digest=?) ORDER BY seq DESC LIMIT 1""",
                     (name, digest, digest)).fetchone()
    return json.loads(row[0]) if row else None


def _baseline(path=None):
    probe = engine.probe_path()
    default = _RUNTIME / "src"
    source = Path(path or os.environ.get("B3D_BLENDER_SOURCE") or default).expanduser().resolve()
    if not source.is_dir():
        raise B3DError("NOT_FOUND", "找不到 Blender 原始碼，請提供 --path 或 B3D_BLENDER_SOURCE。",
                       {"path": str(source), "build_id": probe.get("build_id")})
    digest, files = _manifest(source, importing=True)
    item = dict(name="official", path=str(source), origin=str(source),
                build_id=probe.get("build_id"), executable=probe.get("path"),
                binary_id=probe.get("binary_id") or probe.get("build_id"),
                source_digest=digest, file_count=len(files), baseline_digest=digest,
                source_match="unverified")
    if digest == _SOURCE_4518:
        record = _RUNTIME / "blender-4.5.18-source.json"
        if record.is_file():
            item["release"] = json.loads(record.read_text(encoding="utf-8-sig"))
        item["source_match"] = "official_release" if item["build_id"] == _BUILD_4518 else "source_only"
    return item


def snapshot(root: Path, name: str, base: str | None = None) -> dict:
    """Resolve the branch tip, or an exact historical revision, and verify its bytes."""
    if isinstance(name, str) and name.startswith("sha256:"):
        from .forge_channel import resolve
        build = resolve(root, name)
        if build.get("profile") == "official":
            return snapshot(root, "official", base)
        digest = build.get("source_digest")
        if base is not None and digest != base:
            raise B3DError("REVISION_CONFLICT", "建置與指定來源版本不一致。")
        with closing(_connect(root)) as db:
            row = db.execute("SELECT metadata FROM source_log WHERE digest=? ORDER BY seq LIMIT 1",
                             (digest,)).fetchone()
        if not row:
            raise B3DError("NOT_FOUND", "此建置的來源樹未保留。", {"build_id": name})
        data = json.loads(row[0])
        verify(data)
        return dict(data, requested_build_id=name)
    if _name(name) == "official":
        item = _baseline()
        if base is not None and base != item["source_digest"]:
            raise B3DError("REVISION_CONFLICT", "基準原始碼版本已改變。")
        return item
    with closing(_connect(root)) as db:
        data = _lookup(db, name, base)
    if not data:
        raise B3DError("NOT_FOUND", "找不到來源分支或指定的修訂。", {"name": name, "base": base})
    verify(data)
    return data


def _commit(root, info, expected):
    with closing(_connect(root)) as db, store.transaction(db):
        head = _lookup(db, info["name"])
        actual = head and head["source_digest"]
        if actual != expected:
            raise B3DError("REVISION_CONFLICT", "來源分支已變動，請重新查詢。",
                           {"expected": expected, "actual": actual})
        db.execute("INSERT INTO source_log(name,digest,metadata) VALUES(?,?,?)",
                   (info["name"], info["source_digest"], json.dumps(info)))


def _apply(folder: Path, patch: Path):
    git = shutil.which("git")
    if not git:
        raise B3DError("CAPABILITY_UNAVAILABLE", "套用補丁需要本機 Git。")
    if not patch.is_file() or patch.stat().st_size > _TEXT_LIMIT:
        _bad("請指定不超過 8 MiB 的補丁檔案。")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_CEILING_DIRECTORIES=str(folder.parent), GIT_TERMINAL_PROMPT="0")
    result = subprocess.run([git, "-c", "core.symlinks=false", "apply", "--no-index",
                             "--whitespace=nowarn", "-"], cwd=folder, env=env, input=patch.read_bytes(),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        _bad("補丁無法套用，來源未更新。", diagnostic=result.stdout.decode("utf8", "replace")[-4096:])


def _save(root, source, name, patch=None):
    expected = source["source_digest"] if patch else None
    directory = _directory(root)
    with closing(_connect(root)) as db:
        current = _lookup(db, name)
        if (current and current["source_digest"]) != expected:
            raise B3DError("REVISION_CONFLICT", "分支已存在或來源摘要過期。")
    work = Path(tempfile.mkdtemp(prefix="src-", dir=directory))
    try:
        digest, files = _manifest(Path(source["path"]), source["name"] == "official", work)
        if digest != source["source_digest"]:
            raise B3DError("REVISION_CONFLICT", "複製期間來源已改變。")
        info = dict(source, name=name, path=str(work), parent_digest=expected)
        if patch:
            _apply(work, Path(patch))
            digest, files = _manifest(work)
            if digest == expected:
                _bad("補丁未更動來源內容。")
            info["source_match"] = "modified"
        else:
            info.update(baseline_digest=digest, forked_from=source["name"])
        info.update(source_digest=digest, file_count=len(files))
        _commit(root, info, expected)
        return info
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise


def _fork(root, p):
    name = _name(p.get("name"))
    if name.lower() == "official":
        _bad("不可改寫官方來源。")
    ref = p.get("from", "official")
    if ref == "official" or (ref.startswith("sha256:") and p.get("path")):
        src = _baseline(p.get("path"))
        if ref != "official" and ref != src.get("build_id"):
            raise B3DError("NOT_FOUND", "無法對應此建置的原始碼。", {"build_id": ref})
    else:
        if p.get("path"):
            _bad("由既有分支再分支時不可重新指定來源。")
        src = snapshot(root, ref)
    return _save(root, src, name)


def _text(path):
    if path.stat().st_size > _TEXT_LIMIT:
        _bad("單檔超過 8 MiB，請使用 --export。")
    return path.read_bytes().decode("utf-8")


def _read(source, rel):
    path = PureWindowsPath(rel)
    if (not rel or path.anchor or ".." in path.parts or ":" in rel
            or any(p.lower() in (".git", ".b3d") for p in path.parts)):
        _bad("檔案必須位於來源樹內。")
    target = Path(source["path"])
    for part in path.parts:
        target /= part
        _check_file(target)
    if not target.is_file():
        _bad("請指定普通檔案。")
    return _text(target)


def _diff(root, source):
    if source["source_digest"] == source["baseline_digest"]:
        return dict(changed=[], diff="")
    baseline = snapshot(root, source["name"], source["baseline_digest"])
    old, new = Path(baseline["path"]), Path(source["path"])
    _, a = _manifest(old)
    _, b = _manifest(new)
    changed = sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))
    diff = []
    for rel in changed:
        try:
            before = _text(old / rel).splitlines(True) if rel in a else []
            after = _text(new / rel).splitlines(True) if rel in b else []
        except (UnicodeError, B3DError):
            diff.append(f"Binary or large file changed: {rel}\n")
            continue
        for line in difflib.unified_diff(before, after, f"a/{rel}" if rel in a else "/dev/null",
                                         f"b/{rel}" if rel in b else "/dev/null"):
            diff.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return dict(changed=changed, diff="".join(diff))


def dispatch(root: Path, request: dict) -> dict:
    p = request["parameters"]
    try:
        if request["operation"] == "engine.fork":
            return _fork(root, p)
        actions = [k for k in ("diff", "apply", "export", "read") if p.get(k)]
        if len(actions) > 1:
            _bad("一次只能執行一個來源動作。")
        name, base = p.get("engine", "official"), p.get("base")
        if p.get("apply"):
            if name == "official" or name.startswith("sha256:") or not base:
                _bad("套用補丁需指定獨立來源分支與 --base。")
            current = snapshot(root, name)
            if current["source_digest"] != base:
                raise B3DError("REVISION_CONFLICT", "來源摘要過期。", {"actual": current["source_digest"]})
            return _save(root, current, name, p["apply"])
        source = snapshot(root, name, base)
        if p.get("read"):
            source["content"] = _read(source, p["read"])
        elif p.get("diff"):
            source.update(_diff(root, source))
        elif p.get("export"):
            dest = Path(p["export"]).expanduser().resolve()
            if dest.exists() or dest.is_relative_to(Path(source["path"])):
                _bad("匯出需使用尚不存在且位於來源樹外的目錄。")
            dest.mkdir(parents=True, exist_ok=False)
            digest, _ = _manifest(Path(source["path"]), name == "official", dest)
            if digest != source["source_digest"]:
                raise B3DError("REVISION_CONFLICT", "來源在匯出期間改變。")
            source["export"] = str(dest)
        return source
    except FileNotFoundError as exc:
        raise B3DError("NOT_FOUND", "來源檔案不存在。", {"path": str(exc.filename)}) from exc
    except (OSError, UnicodeError, subprocess.TimeoutExpired) as exc:
        _bad("來源操作無法完成。", reason=str(exc))
