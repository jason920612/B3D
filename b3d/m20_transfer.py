"""Transfer an already authenticated M20 index row. No trust discovery or extraction."""
from contextlib import closing, contextmanager
from hashlib import file_digest, sha256
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from ipaddress import ip_address
import errno
import os
from pathlib import Path
import re
import shutil
import ssl
import stat
import tempfile
from time import monotonic
from urllib.parse import urlsplit

from . import B3DError


def _require(condition, message, code="INVALID_ARGUMENT", **details):
    if not condition:
        raise B3DError(code, message, details)


def _digest(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def _layout(row):
    _require(isinstance(row, dict) and _digest(row.get("artifact_id")) and
             type(row.get("size")) is int and row["size"] > 0 and
             isinstance(row.get("chunks"), list) and row["chunks"], "缺少有效的封裝分塊資料。")
    offset = 0
    sizes = {}
    for i, part in enumerate(row["chunks"]):
        _require(isinstance(part, dict) and type(part.get("offset")) is int and
                 part["offset"] == offset and type(part.get("size")) is int and
                 0 < part["size"] <= 4 * 1024 * 1024 and _digest(part.get("sha256")),
                 "區塊必須從零開始連續排列，且每塊至多 4 MiB。", chunk=i)
        size = part["size"]
        _require(sizes.setdefault(part["sha256"], size) == size, "同一區塊的長度不一致。")
        offset += size
    _require(offset == row["size"], "分塊長度總和與封裝長度不同。")
    return sizes


def _endpoint(url, row):
    _require(isinstance(url, str) and url.isascii() and not re.search(r"[\x00-\x20\x7f\\#]", url),
             "需要單一完整封裝 URL。")
    try:
        parsed = urlsplit(url)
        host, port = parsed.hostname, parsed.port
    except ValueError as exc:
        raise B3DError("INVALID_ARGUMENT", "無法解析封裝網址。") from exc
    _require(host and port != 0 and parsed.username is None and "%" not in host and
             parsed.scheme in ("http", "https"), "封裝網址或通訊協定不允許。", "PERMISSION_DENIED")
    if parsed.scheme == "http":
        # Do not ask DNS to resolve the test-only localhost exception.
        host = "127.0.0.1" if host == "localhost" else host
        try:
            loopback = ip_address(host).is_loopback
        except ValueError:
            loopback = False
        _require(loopback, "HTTP 僅允許本機回送測試，其他主機須使用 HTTPS。", "PERMISSION_DENIED")
    parts = parsed.path.split("/")
    _require(len(parts) > 1 and parts[0] == "" and
             all(re.fullmatch(r"[A-Za-z0-9_~.+-]+", p) and p not in (".", "..") for p in parts[1:]),
             "封裝路徑必須由明確的目錄名和檔名組成。", "PERMISSION_DENIED")
    if "filename" in row:
        name = row["filename"]
        _require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_~.+-]+", name)
                 and name not in (".", "..") and parts[-1] in (name, row["artifact_id"] + "." + name),
                 "URL 檔名與已驗證的封裝名稱不符。", "PERMISSION_DENIED")
    return parsed.scheme, host, port, parsed.path + ("?" + parsed.query if parsed.query else "")


def _local(value):
    path = Path(value)
    _require(".." not in path.parts and "\x00" not in str(path) and not str(path).startswith(("//", "\\\\")),
             "請指定本機路徑。", "PERMISSION_DENIED")
    path = path.absolute()
    _require(path.name and (os.name != "nt" or all(
        ":" not in p and p == p.rstrip(" .") and not Path(p).is_reserved() for p in path.parts[1:])),
        "請指定一般本機目錄或檔案。", "PERMISSION_DENIED")
    for member in (*reversed(path.parents), path):
        try:
            info = member.lstat()
        except FileNotFoundError:
            continue
        _require(not stat.S_ISLNK(info.st_mode) and
                 not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                 "傳輸位置不可包含連結或接合點。", "PERMISSION_DENIED")
    return path


def _valid(path, size, expected):
    _local(path)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    _require(stat.S_ISREG(info.st_mode), "快取或目的地不是一般檔案。", "PERMISSION_DENIED")
    if info.st_size != size:
        return False
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest() == expected


@contextmanager
def _temporary(folder):
    with tempfile.NamedTemporaryFile(dir=folder, prefix=".m20-", delete=False) as out:
        path = Path(out.name)
        try:
            yield out, path
        finally:
            out.close()
            path.unlink(missing_ok=True)


def _sync(out):
    out.flush()
    os.fsync(out.fileno())
    out.close()


def _store(cache, part, data):
    target = _local(cache / part["sha256"])
    with _temporary(cache) as (out, path):
        out.write(data)
        _sync(out)
        os.replace(path, target)


def _read(response, part, stats):
    data = bytearray()
    while len(data) < part["size"]:
        packet = response.read1(min(65536, part["size"] - len(data)))
        if not packet:
            raise B3DError("EXECUTION_FAILED", "封裝傳輸中斷，請重試以續傳。",
                           {"offset": part["offset"], "incomplete_bytes":len(data)}, retryable=True)
        stats["downloaded_bytes"] += len(packet)
        data.extend(packet)
    _require(sha256(data).hexdigest() == part["sha256"], "下載區塊摘要不符。", "INTEGRITY_ERROR",
             offset=part["offset"])
    return data


def _request(endpoint, row, part, missing, cache, stats):
    scheme, host, port, target = endpoint
    headers = {"Accept-Encoding": "identity"}
    start = part["offset"]
    end = start + part["size"] - 1
    headers["Range"] = f"bytes={start}-{end}"
    client = HTTPSConnection if scheme == "https" else HTTPConnection
    while True:
        log = {"range":headers.get("Range"), "status":None}
        stats["request_log"].append(log)
        stats["requests"] += 1
        try:
            with closing(client(host, port, timeout=30)) as conn:
                conn.request("GET", target, headers=headers)
                with conn.getresponse() as response:
                    status = log["status"] = response.status
                    if "Range" in headers and status in (400, 405, 416, 501):
                        del headers["Range"]
                        continue
                    _require(not 300 <= status < 400, "拒絕封裝下載轉址。", "PERMISSION_DENIED")
                    if status not in (200, 206):
                        raise B3DError("NOT_FOUND" if status == 404 else "EXECUTION_FAILED",
                                       "封裝伺服器未回傳要求的內容。", {"status":status},
                                       retryable=status in (408, 429) or status >= 500)
                    full = status == 200
                    if full:
                        stats["mode"] = "full"
                    expected = row["size"] if full else part["size"]
                    content_range = response.getheader("Content-Range")
                    _require((content_range is None if full else
                              "Range" in headers and content_range == f"bytes {start}-{end}/{row['size']}"),
                             "伺服器回傳的區段與請求不同。", "INTEGRITY_ERROR")
                    length = response.getheader("Content-Length")
                    encoding = response.getheader("Transfer-Encoding")
                    _require(response.getheader("Content-Encoding","identity").lower() == "identity" and
                             (length is None or length == str(expected)) and
                             (encoding is None or (encoding.lower() == "chunked" and length is None)),
                             "回應長度或編碼不符。", "INTEGRITY_ERROR")
                    for block in row["chunks"] if full else (part,):
                        data = _read(response, block, stats)
                        if block["sha256"] in missing:
                            _store(cache, block, data)
                            missing.remove(block["sha256"])
                            stats["downloaded_chunks"] += 1
                            stats["cached_bytes_written"] += len(data)
                    _require(not response.read(1), "封裝回應超出宣告長度。", "INTEGRITY_ERROR")
                    return
        except ssl.SSLCertVerificationError as exc:
            raise B3DError("PERMISSION_DENIED", "HTTPS 憑證驗證失敗。") from exc
        except (HTTPException, ConnectionError, TimeoutError) as exc:
            raise B3DError("EXECUTION_FAILED", "封裝連線中斷，已驗證的區塊可重用。",
                           {"offset":start}, retryable=True) from exc


def _publish(row, cache, destination):
    with _temporary(destination.parent) as (out, path):
        for part in row["chunks"]:
            src = _local(cache / part["sha256"])
            with src.open("rb") as stream:
                data = stream.read(part["size"] + 1)
            _require(len(data) == part["size"] and sha256(data).hexdigest() == part["sha256"],
                     "重組時區塊發生變更。", "INTEGRITY_ERROR", offset=part["offset"])
            out.write(data)
        _sync(out)
        _require(_valid(path, row["size"], row["artifact_id"]), "重組後整包摘要不符。", "INTEGRITY_ERROR")
        try:
            # No replace: a concurrent publisher or an unrelated file must not be overwritten.
            if os.name == "nt":
                os.rename(path, destination)
            else:
                os.link(path, destination)
        except FileExistsError:
            _require(_valid(destination, row["size"], row["artifact_id"]),
                     "目的檔案已存在且內容不同。", "REVISION_CONFLICT")


def fetch(row, url, cache: Path, destination: Path, *, max_bytes=None) -> dict:
    """Use only a previously authenticated package row. max_bytes limits extra local file bytes."""
    start = monotonic()
    stats = dict(mode="preflight", requests=0, request_log=[], downloaded_bytes=0, reused_bytes=0,
                 downloaded_chunks=0, reused_chunks=0, cached_bytes_written=0, invalid_chunks=0)
    try:
        sizes = _layout(row)
        endpoint = _endpoint(url, row)
        _require(max_bytes is None or (type(max_bytes) is int and max_bytes >= 0), "容量預算必須是非負整數。")
        cache, destination = _local(cache), _local(destination)
        _require(destination != cache and destination not in cache.parents and
                 not (destination.parent == cache and destination.name.lower() in sizes),
                 "目的檔和區塊快取不可重疊。", "PERMISSION_DENIED")
        stats.update(artifact_id=row["artifact_id"], size=row["size"], destination=str(destination),
                     chunk_count=len(row["chunks"]), required_bytes=0)
        if destination.exists():
            _require(_valid(destination, row["size"], row["artifact_id"]),
                     "目的檔案已存在且內容不同。", "REVISION_CONFLICT")
            stats["mode"] = "existing"
        else:
            for directory in (cache, destination.parent):
                directory.mkdir(parents=True, exist_ok=True)
                _local(directory)
            missing = set()
            for key, size in sizes.items():
                target = cache / key
                if not _valid(target, size, key):
                    missing.add(key)
                    stats["invalid_chunks"] += int(target.exists())
            needed = sum(sizes[key] for key in missing)
            stats["required_bytes"] = required = needed + row["size"]
            stats["reused_chunks"] = len(row["chunks"]) - len(missing)
            stats["reused_bytes"] = row["size"] - needed
            same_device = cache.stat().st_dev == destination.parent.stat().st_dev
            if ((max_bytes is not None and max_bytes < required) or
                    shutil.disk_usage(cache).free < (required if same_device else needed) or
                    shutil.disk_usage(destination.parent).free < row["size"]):
                raise B3DError("RESOURCE_EXHAUSTED", "容量不足以保存缺塊及組裝封裝。", {"max_bytes":max_bytes})
            stats["mode"] = "range" if missing else "cache"
            for part in row["chunks"]:
                if part["sha256"] in missing:
                    _request(endpoint, row, part, missing, cache, stats)
            _publish(row, cache, destination)
    except B3DError as exc:
        exc.details.update(stats, elapsed_ms=round((monotonic()-start)*1000, 3))
        raise
    except OSError as exc:
        code = ("RESOURCE_EXHAUSTED" if exc.errno in (errno.ENOSPC, errno.EDQUOT)
                else "PERMISSION_DENIED" if isinstance(exc, PermissionError) else "EXECUTION_FAILED")
        raise B3DError(code, "無法讀寫傳輸檔案或取得封裝。",
                       dict(stats, errno=exc.errno, elapsed_ms=round((monotonic()-start)*1000, 3)),
                       retryable=code == "EXECUTION_FAILED") from exc
    return dict(stats, elapsed_ms=round((monotonic()-start)*1000, 3))
