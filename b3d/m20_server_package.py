"""專服交接時僅展開已指定索引摘要的本機同平台伺服器。"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import re
import sys
from tempfile import TemporaryDirectory

from . import B3DError, m20_archive, m20_stage


def _check_network(contract, path):
    fields = {"network_version", "physics_profile", "tick_rate",
              "schema_digest", "action_digest", "simulation_digest"}
    actual = json.loads(path.read_bytes(), object_pairs_hook=m20_stage._object)
    if (not isinstance(contract, dict) or contract.keys() != fields
            or type(contract["tick_rate"]) is not int or contract["tick_rate"] <= 0
            or any(not isinstance(contract[k], str) or not contract[k].strip()
                   for k in fields - {"tick_rate"})
            or any(not re.fullmatch("[0-9a-f]{64}", contract[k])
                   for k in fields if k.endswith("_digest"))
            or m20_archive._json(actual) != m20_archive._json(contract)):
        raise ValueError("伺服器交握契約無效或與發行索引不符。")


def stage(index: Path, index_sha256: str, destination: Path) -> dict:
    """驗證後一次發佈到新目錄，保留完整伺服器包，不啟動程序。"""
    if sys.platform not in {"win32", "linux"} or platform.machine().lower() not in {"amd64", "x86_64"}:
        raise ValueError("目前只支援 Windows 和 Linux x64 專服。")
    host = "windows-x64" if os.name == "nt" else "linux-x64"
    exe = "b3d-server.exe" if os.name == "nt" else "b3d-server"
    destination = destination.absolute()
    if os.path.lexists(destination) or destination.resolve() != destination:
        raise ValueError("專服目的地必須是未使用且不經連結的路徑。")
    m20_stage._regular(index)
    raw = index.read_bytes()
    if m20_archive._digest(raw) != index_sha256:
        raise ValueError("發行索引 SHA-256 不符。")
    try:
        data = json.loads(raw, object_pairs_hook=m20_stage._object)
        rows = [r for r in data["packages"] if r["product"] == "server" and r["platform"] == host]
        if len(rows) != 1:
            raise ValueError("發行索引必須包含唯一的本平台專服封裝。")
        release, data, row = m20_stage._index(raw, index_sha256, rows[0])
        package = index.parent / row["filename"]
        contract = data["compatibility"]["network"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=destination.parent, prefix=".b3d-server-") as temp:
            ready = Path(temp) / "server"
            m20_stage.stage(index, index_sha256, row, package, ready)
            _check_network(contract, ready / "handshake.json")
            with (ready / exe).open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            m20_stage._publish(ready, destination)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("專服索引或封裝格式錯誤。") from exc
    except B3DError as exc:
        raise OSError(exc.message) from exc
    return {"release_id": release, "executable": str(destination / exe),
            "sha256": digest, "handshake": contract, "index_sha256": index_sha256}
