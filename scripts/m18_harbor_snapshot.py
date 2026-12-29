"""唯讀核對 M18 原封回歸使用的 Windows 編輯器、伺服器與離線展開副本。"""
from hashlib import file_digest, sha256
import json
from pathlib import Path
import stat

PLATFORM = "windows-x64"
EDITOR_FILES = ("blender.py", "client.py", "parity.py", "desktop.py")


def _digest(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return sha256(raw.encode("utf8")).hexdigest()


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("發行索引包含重複欄位")
    return obj


def _check_path(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("驗收目錄不可含連結或重新解析點")
    return info.st_mode


def _snapshot(path):
    if not stat.S_ISDIR(_check_path(path)):
        raise ValueError("找不到驗收目錄")
    entries = {}
    pending = [path]
    while pending:
        for child in pending.pop().iterdir():
            name = child.relative_to(path).as_posix()
            mode = _check_path(child)
            if stat.S_ISDIR(mode):
                entries[name + "/"] = None
                pending.append(child)
            elif stat.S_ISREG(mode):
                with child.open("rb") as stream:
                    entries[name] = file_digest(stream, "sha256").hexdigest()
            else:
                raise ValueError("驗收目錄不可含特殊檔案")
    return entries


def tree(path: Path) -> str:
    """按相對路徑及內容計算完整樹摘要，含空目錄，不受檔案時間影響。"""
    try:
        return _digest(_snapshot(path))
    except OSError:
        raise ValueError("無法完整讀取驗收目錄") from None


def _package(base, index, product):
    from b3d.m20_archive import verify as verify_archive

    row, = [p for p in index["packages"] if p["product"] == product and p["platform"] == PLATFORM]
    filename = f"b3d-{product}-{PLATFORM}.zip"
    if row["filename"] != filename:
        raise ValueError("封包檔名不符")
    archive = Path("packages") / filename
    # 使用封版工具的唯讀查核，涵蓋整包、分塊、manifest 及 ZIP 內每個檔案。
    manifest = verify_archive(base / archive, row)
    if manifest["plan_id"] != index["plan_id"] or manifest["worlds"] != index["worlds"]:
        raise ValueError("清單與發行索引不同")
    expected = {f["path"]: f["sha256"] for f in manifest["files"]}
    expected["manifest.json"] = row["manifest_digest"]
    relative = Path("離線 測試") / PLATFORM / product
    snapshot = _snapshot(base / relative)
    if {k: v for k, v in snapshot.items() if v is not None} != expected:
        raise ValueError("展開檔案與封包不同")
    return dict(path=archive.as_posix(), sha256=row["artifact_id"], manifest_sha256=row["manifest_digest"],
                expanded=relative.as_posix(), tree_sha256=_digest(snapshot), files=len(expected)), expected


def verify(base: Path) -> dict:
    """包體或展開內容不一致時拒絕驗收。舊版本來源差異另由 source_match 報告。"""
    phase = "packages/index.json"
    try:
        for folder in (base, base / "packages", base / "離線 測試", base / "離線 測試" / PLATFORM):
            _check_path(folder)
        _check_path(base / phase)
        raw = (base / phase).read_bytes()
        index = json.loads(raw, object_pairs_hook=_unique)
        release = index.pop("release_id")
        if release != _digest(index):
            raise ValueError("發行索引摘要不符")
        packages, sources = {}, {}
        for product in ("editor", "server"):
            phase = f"packages/b3d-{product}-{PLATFORM}.zip"
            packages[product], files = _package(base, index, product)
            if product == "editor":
                repo = Path(__file__).resolve().parents[1]
                for name in EDITOR_FILES:
                    phase = "game/editor/" + name
                    _check_path(repo / phase)
                    current = sha256((repo / phase).read_bytes()).hexdigest()
                    sources[phase] = dict(package_sha256=files[phase], source_sha256=current,
                                          match=files[phase] == current)
        return dict(release_id=release, index_sha256=sha256(raw).hexdigest(), packages=packages,
                    sources=sources, source_match=all(s["match"] for s in sources.values()))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise ValueError(f"封版內容驗證失敗 {phase}") from None
