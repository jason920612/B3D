"""以穩定 ID 比對可寫欄位。座標及父鏈皆以規範化資產為準。"""
from copy import deepcopy
from hashlib import sha256
import math

from . import B3DError

FIELDS = ("matrix", "position", "parent", "visible", "materials", "base_color",
          "camera", "light", "components", "delete")
XYZ = (3, 7, 11)


def fields(asset):
    result = {}
    for entity, node in asset["nodes"].items():
        slots = node.get("materials", [])
        matrix = node["matrix"]
        row = {"name": node.get("name", entity), "matrix": matrix, "parent": node.get("parent"),
               "position": [matrix[i] for i in XYZ], "visible": node.get("visible", True),
               "materials": slots, "components": node.get("components", {}), "delete": False}
        if slots and slots[0] in asset["materials"]:
            row["base_color"] = asset["materials"][slots[0]]["base_color"]
        for key in ("light", "camera"):
            if key in node:
                row[key] = node[key]
        result[entity] = row
    return result


def _vector(value, n):
    return isinstance(value, list) and len(value) == n and all(
        type(x) in (float, int) and abs(x) <= 1e30 and math.isfinite(x) for x in value)


def _check(asset, entity, key, value):
    if key == "matrix":
        if _vector(value, 16) and value[12:] == [0, 0, 0, 1]:
            a, b, c, _, d, e, f, _, g, h, i = value[:11]
            return abs(a*(e*i - f*h) - b*(d*i - f*g) + c*(d*h - e*g)) > 1e-15
        return False
    if key == "position":
        return _vector(value, 3)
    if key == "base_color":
        return _vector(value, 4) and all(0 <= x <= 1 for x in value)
    if key == "materials":
        return isinstance(value, list) and all(isinstance(mid, str) and mid in asset["materials"] for mid in value)
    if key == "parent":
        return value is None or isinstance(value, str) and value != entity and value in asset["nodes"]
    if key == "visible":
        return type(value) is bool
    if key == "delete":
        return value is True
    if key in ("light", "camera", "components"):
        existing = asset["nodes"][entity].get(key, {})
        return isinstance(value, dict) and value.keys() == existing.keys()
    return False


def validate(source, changes):
    if not isinstance(changes, list) or not changes:
        raise B3DError("INVALID_ARGUMENT", "請指定至少一個要修改的欄位。")
    asset = source["asset"]
    snapshot = fields(asset)
    touched = {}
    for change in changes:
        if not isinstance(change, dict) or set(change) != {"entity_id", "field", "value"}:
            raise B3DError("INVALID_ARGUMENT", "修改須包含 entity_id、field、value。")
        entity, key, value = change["entity_id"], change["field"], change["value"]
        if not isinstance(entity, str) or entity not in snapshot or key not in FIELDS or key not in snapshot[entity]:
            raise B3DError("INVALID_ARGUMENT", "指定物件或欄位沒有來源映射。", {"change": change})
        mapping = source["source_map"].get(entity, {}).get("fields", {})
        link = mapping.get(key, {})
        if link.get("write") not in ("native_copy", "instance", "override"):
            raise B3DError("PERMISSION_DENIED", "此來源欄位為唯讀。", {"change": change})
        if not _check(asset, entity, key, value):
            raise B3DError("INVALID_ARGUMENT", "值與來源欄位不符。", {"change": change})
        keys = touched.setdefault(entity, set())
        group = {"matrix", "position"} if key in ("matrix", "position") else {key}
        if keys & group or "delete" in keys or (key == "delete" and keys):
            raise B3DError("INVALID_ARGUMENT", "同一批不可重複或覆蓋同一欄位。", {"change": change})
        keys.add(key)
    return snapshot


def _parents(snapshot, entity):
    seen = set()
    while entity is not None:
        if entity in seen or entity not in snapshot:
            raise B3DError("INVALID_ARGUMENT", "父子階層循環或指向不存在的實體。", {"entity_id": entity})
        seen.add(entity)
        entity = snapshot[entity].get("parent")
        if entity is not None:
            yield entity


def local_position(asset, mount, entity, world):
    """依序反解掛載與祖先的仿射變換，可處理非等比縮放與鏡射。"""
    chain = list(_parents(asset["nodes"], entity))
    matrices = ([mount] if mount else []) + [asset["nodes"][p]["matrix"] for p in reversed(chain)]
    point = world
    for matrix in matrices:
        rows = [matrix[i:i+3] + [point[i//4] - matrix[i+3]] for i in (0, 4, 8)]
        for col in range(3):
            pivot = max(range(col, 3), key=lambda i: abs(rows[i][col]))
            rows[col], rows[pivot] = rows[pivot], rows[col]
            divisor = rows[col][col]
            if abs(divisor) < 1e-15:
                raise B3DError("INVALID_ARGUMENT", "來源變換不可逆。", {"entity_id": entity})
            rows[col] = [x/divisor for x in rows[col]]
            for i in range(3):
                if i != col:
                    rows[i] = [x - rows[i][col]*y for x, y in zip(rows[i], rows[col])]
        point = [row[-1] for row in rows]
    return point


def compare(base, current, changes):
    """回傳有效寫入及衝突。先去掉提案未修改、或已等值的欄位。"""
    before = validate(base, changes)
    now = fields(current["asset"])
    conflicts, effective = [], []
    for change in changes:
        entity, key, value = change["entity_id"], change["field"], change["value"]
        row = before[entity]
        current_row = now.get(entity, {"delete": True})
        if row[key] == value or current_row.get(key) == value:
            continue
        reason = None
        if entity not in now or (key == "delete" and row != current_row):
            reason = "delete_edit"
        elif row[key] != current_row.get(key):
            reason = "same_field"
        elif key in ("position", "matrix", "parent"):
            for parent in (entity, *_parents(before, entity)):
                if parent not in now or before[parent]["parent"] != now[parent]["parent"] or (
                        parent != entity and before[parent]["matrix"] != now[parent]["matrix"]):
                    reason = "parent_transform"
                    break
        elif key == "base_color" and row["materials"][:1] != current_row["materials"][:1]:
            reason = "material_binding"
        elif key == "materials" and row.get("base_color") != current_row.get("base_color"):
            reason = "material_binding"
        if reason:
            conflicts.append({"entity_id": entity, "field": key, "reason": reason, "base": row[key],
                              "current": current_row.get(key), "proposed": value,
                              "base_entity": row, "current_entity": current_row,
                              "source": base["source_map"].get(entity)})
        effective.append(change)
    return effective, conflicts


def apply(source, changes):
    """外部格式的修改留在實例覆寫，匯出時才產生新的原生檔。"""
    validate(source, changes)
    asset = deepcopy(source["asset"])
    for change in sorted(changes, key=lambda item: item["field"] == "base_color"):
        entity, key, value = change["entity_id"], change["field"], change["value"]
        node = asset["nodes"][entity]
        if key == "delete":
            del asset["nodes"][entity]
        elif key == "position":
            for i, x in zip(XYZ, value):
                node["matrix"][i] = x
        elif key == "base_color":
            if not node["materials"]:
                raise B3DError("INVALID_ARGUMENT", "第 0 個材質槽是空的。")
            old = node["materials"][0]
            mid = "instance-" + sha256(entity.encode()).hexdigest()
            if any(k != entity and mid in n.get("materials", []) for k, n in asset["nodes"].items()):
                raise B3DError("REVISION_CONFLICT", "實例材質已被其他物件引用。")
            asset["materials"][mid] = {**asset["materials"][old], "base_color": value}
            node["materials"][0] = mid
        else:
            node[key] = value
    snapshot = fields(asset)
    for entity in snapshot:
        list(_parents(snapshot, entity))
    return asset
