"""M08 靜態交換的來源鎖、識別配對、座標變換和新副本發布。"""
import base64
from hashlib import sha256
import math
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory

from . import B3DError

IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
Y_TO_Z = [1, 0, 0, 0, 0, 0, -1, 0, 0, 1, 0, 0, 0, 0, 0, 1]


def transpose(a):
    return [a[j * 4 + i] for i in range(4) for j in range(4)]


def mul(a, b):
    return [sum(a[i * 4 + k] * b[k * 4 + j] for k in range(4)) for i in range(4) for j in range(4)]


def vector(a, v, scale=1):
    return [scale * sum(a[4 * i + k] * v[k] for k in range(3)) for i in range(3)]


def matrix(a, basis, scale=1):
    if len(a) != 16 or a[12:] != [0, 0, 0, 1] or not all(math.isfinite(x) for x in a):
        raise B3DError("INVALID_ARGUMENT", "僅接受有限的仿射矩陣。")
    det = (a[0] * (a[5] * a[10] - a[6] * a[9]) + a[1] * (a[6] * a[8] - a[4] * a[10])
           + a[2] * (a[4] * a[9] - a[5] * a[8]))
    if not math.isfinite(det) or det == 0:
        raise B3DError("INVALID_ARGUMENT", "奇異變換無法保留法線。")
    result = mul(mul(basis, a), transpose(basis))
    for i in (3, 7, 11):
        result[i] *= scale
    return result


def loss(asset, params, path, feature):
    item = {"path": path, "feature": feature}
    if not params.get("allow_loss") is True:
        raise B3DError("CAPABILITY_UNAVAILABLE", "無法無損表示此特性。", item)
    asset["losses"].append(item)


def mime(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    raise B3DError("CAPABILITY_UNAVAILABLE", "貼圖需為 PNG 或 JPEG。")


class Source:
    def __init__(self, path, params):
        self.path = path.resolve()
        self.root = Path(params.get("dependency_root") or self.path.parent).resolve()
        self.params = params
        self.files = {}
        self.asset = {"nodes": {}, "meshes": {}, "materials": {}, "textures": {}, "losses": [],
                      "metadata": {"pairing": {}}, "dependencies": []}
        self.read(self.path)

    def read(self, ref, owner=None, chain=None):
        parent = owner or self.path
        path = (parent.parent / ref).resolve()
        chain = [*(chain or ([str(parent)] if path != self.path else [])), str(ref)]
        if not path.is_relative_to(self.root):
            raise B3DError("PERMISSION_DENIED", "依賴超出授權根目錄。", {"chain": chain})
        if not path.is_file():
            raise B3DError("MISSING_DEPENDENCY", "找不到來源或相依檔。", {"chain": chain})
        if path not in self.files:
            if len(self.files) >= 4096 or path.stat().st_size + sum(map(len, self.files.values())) > 512 << 20:
                raise B3DError("RESOURCE_EXHAUSTED", "交換檔案超出配額。")
            self.files[path] = path.read_bytes()
        raw = self.files[path]
        item = {"path": str(path), "sha256": sha256(raw).hexdigest(), "chain": chain}
        if item not in self.asset["dependencies"]:
            self.asset["dependencies"].append(item)
        return raw

    def texture(self, data, color_space):
        key = "texture." + sha256(data).hexdigest() + "." + color_space
        self.asset["textures"][key] = {"mime": mime(data), "data": base64.b64encode(data).decode(),
                                       "color_space": color_space}
        return key

    def pair(self):
        nodes = self.asset["nodes"]
        old = (self.params.get("previous") or {}).get("nodes", {})
        manual = self.params.get("pairing") or {}
        pending, ids = [], {}
        names, candidates = {}, {}
        for key, node in nodes.items():
            names.setdefault(node["name"], []).append(key)
        for key, node in old.items():
            candidates.setdefault(node["name"], []).append(key)
        for key, node in nodes.items():
            embedded = node["source"].get("persistent_id")
            possible = candidates.get(node["name"], [])
            if key in manual:
                uid = manual[key]
                if old and uid not in old and uid is not None:
                    pending.append({"source": key, "unknown_id": uid})
            elif embedded:
                uid = embedded
            elif not old:
                uid = None
            elif node["name"] and len(possible) == len(names[node["name"]]) == 1:
                uid = possible[0]
            else:
                uid = None
                pending.append({"source": key, "candidates": possible})
            if uid is None:
                namespace = self.params.get("portable_namespace")
                identity = f"{self.path}|{key}" if namespace is None else f"b3d.node/1:{len(namespace)}:{namespace}:{key}"
                uid = "node." + sha256(identity.encode()).hexdigest()[:24]
                while uid in old:
                    uid += ".new"
            if not isinstance(uid, str) or not uid or uid in ids.values():
                pending.append({"source": key, "duplicate_or_invalid": uid})
            ids[key] = uid
        pending.extend({"unknown_source": k} for k in manual if k not in nodes)
        if pending:
            raise B3DError("REVISION_CONFLICT", "請明示無法唯一辨認的物件配對。", {"pending": pending})
        for key, node in nodes.items():
            node["source"]["key"] = key
            if node["parent"] is not None:
                node["parent"] = ids[node["parent"]]
        self.asset["nodes"] = {ids[k]: n for k, n in nodes.items()}
        self.asset["metadata"]["pairing"] = ids
        return self.asset


def _format(path, params):
    fmt = (params.get("format") or path.suffix[1:]).lower()
    if fmt not in {"gltf", "glb", "usda", "usdc", "usd"}:
        raise B3DError("CAPABILITY_UNAVAILABLE", "未知交換格式。", {"format": fmt})
    return fmt


def _adapter(fmt):
    if fmt in {"glb", "gltf"}:
        from . import m8_exchange_gltf as adapter
    else:
        try:
            from . import m8_exchange_usd as adapter
        except ImportError as exc:
            raise B3DError("CAPABILITY_UNAVAILABLE", "USD 交換需要 usd-core==25.11。") from exc
    return adapter


def import_asset(path: Path, params: dict) -> dict:
    fmt = _format(path, params)
    try:
        source = Source(path, params)
        _adapter(fmt).load(source, fmt)
        return source.pair()
    except (LookupError, ValueError, ArithmeticError, TypeError, AttributeError, struct.error, RuntimeError) as exc:
        raise B3DError("INVALID_ARGUMENT", "交換來源無效。", {"path": str(path), "reason": str(exc)}) from exc


def export_asset(asset: dict, path: Path, params: dict) -> dict:
    fmt = _format(path, params)
    if path.exists():
        raise B3DError("REVISION_CONFLICT", "匯出必須指定新目的地。", {"path": str(path)})
    path.parent.mkdir(exist_ok=True, parents=True)
    published = []
    copy = dict(asset, losses=[])
    try:
        with TemporaryDirectory(dir=path.parent) as temp:
            dest = Path(temp) / path.name
            _adapter(fmt).save(copy, dest, fmt, params)
            # 同磁碟排他性發布，先相依檔後入口。失敗只撤回本次建立的新連結。
            files = sorted(Path(temp).iterdir(), key=lambda p: p == dest)
            for p in files:
                target = path.parent / p.name
                os.link(p, target)
                published.append(target)
    except Exception as exc:
        for target in reversed(published):
            target.unlink(missing_ok=True)
        if isinstance(exc, FileExistsError):
            raise B3DError("REVISION_CONFLICT", "目的地已有同名依賴。", {"path": str(path)}) from exc
        if isinstance(exc, (LookupError, ValueError, ArithmeticError, TypeError, AttributeError, struct.error, RuntimeError)):
            raise B3DError("INVALID_ARGUMENT", "交換資料無效。", {"reason": str(exc)}) from exc
        raise
    return {"path": str(path), "format": fmt, "files": [str(p) for p in published], "losses": copy["losses"]}
