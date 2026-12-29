"""mesh-v1：只求值有界數值表達式，工具不能取得 Python 物件或 I/O。"""
import math
import operator
import re

from . import B3DError


_BINARY = {"+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.truediv,
           "%": operator.mod, "min": min, "max": max}
_UNARY = {"sin": math.sin, "cos": math.cos, "floor": math.floor, "abs": abs, "sqrt": math.sqrt}
_PERMISSIONS = {"input.read", "output.stage"}
_BOUNDS = {"minimum": operator.ge, "maximum": operator.le,
           "exclusiveMinimum": operator.gt, "exclusiveMaximum": operator.lt}
_ID = re.compile(r"[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)+")
_VERSION = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")
_OUTPUTS = {"vertices": {"type": "array"}, "faces": {"type": "array"}, "area": {"type": "number"}}


def _check(ok, path, reason="不符合 mesh-v1 契約"):
    if not ok:
        raise B3DError("INVALID_ARGUMENT", f"{path}：{reason}", {"path": path})


def _limit(ok, path):
    if not ok:
        raise B3DError("RESOURCE_EXHAUSTED", f"{path} 超過 mesh-v1 上限", {"path": path})


def _keys(obj, path, expected):
    _check(isinstance(obj, dict) and set(obj) == set(expected.split()), path, "清單欄位缺少或不受支援")


def _names(names, path):
    _check(isinstance(names, list) and len(names) <= 64
           and all(isinstance(n, str) and re.fullmatch(r"[A-Za-z][\w.:-]{0,127}", n) for n in names)
           and len(names) == len(set(names)), path)


def _number(value, path):
    _check(type(value) in (int, float) and abs(value) <= 1e12, path, "需要絕對值不超過 10¹² 的有限數值")
    return value


def _value(value, spec, path):
    _number(value, path)
    if spec["type"] == "integer":
        _check(type(value) is int, path, "需要整數")
    for bound, check in _BOUNDS.items():
        if bound in spec:
            _check(check(value, spec[bound]), path, f"不滿足 {bound}={spec[bound]}")
    return value


def validate_inputs(manifest: dict, inputs: dict) -> dict:
    """針對已驗證的清單套用輸入型別、上下界及選填預設值。"""
    schema = manifest["inputs"]
    props = schema["properties"]
    _check(isinstance(inputs, dict) and inputs.keys() <= props.keys(), "inputs", "包含未宣告的輸入")
    for name in schema["required"]:
        _check(name in inputs, f"inputs.{name}", "必要輸入缺失")
    return {name: _value(inputs.get(name, spec.get("default")), spec, f"inputs.{name}")
            for name, spec in props.items()}


def _schema(manifest):
    _keys(manifest, "manifest", "manifest_version kind id version description runtime requires "
          "permissions deterministic inputs outputs program examples")
    _check(manifest["manifest_version"] == "1.0" and manifest["kind"] == "tool"
           and manifest["runtime"] == "mesh-v1" and manifest["deterministic"] is True, "runtime")
    for key, pattern in (("id", _ID), ("version", _VERSION)):
        value = manifest[key]
        _check(isinstance(value, str) and len(value) <= 128 and pattern.fullmatch(value), key)
    text = manifest["description"]
    _check(isinstance(text, str) and text.strip() and len(text) <= 4096, "description")
    req = manifest["requires"]
    _keys(req, "requires", "capabilities packages")
    _names(req["capabilities"], "requires.capabilities")
    _check("mesh.create" in req["capabilities"], "requires.capabilities")
    packages = req["packages"]
    _check(isinstance(packages, dict) and len(packages) <= 64, "requires.packages")
    for key, version in packages.items():
        _check(isinstance(key, str) and len(key) <= 128 and _ID.fullmatch(key)
               and isinstance(version, str) and len(version) <= 128 and _VERSION.fullmatch(version),
               "requires.packages")
    _names(manifest["permissions"], "permissions")
    _check(_PERMISSIONS.issubset(manifest["permissions"]), "permissions")
    for key in ("inputs", "outputs"):
        spec = manifest[key]
        _keys(spec, key, "type required properties additionalProperties")
        _check(spec["type"] == "object" and spec["additionalProperties"] is False
               and isinstance(spec["properties"], dict), key)
        _names(spec["required"], key + ".required")
        _check(set(spec["required"]) <= spec["properties"].keys(), key + ".required")
    out = manifest["outputs"]
    _check(out["properties"] == _OUTPUTS and set(out["required"]) == _OUTPUTS.keys(), "outputs")
    schema = manifest["inputs"]
    _check(len(schema["properties"]) <= 64, "inputs.properties")
    for name, spec in schema["properties"].items():
        path = f"inputs.properties.{name}"
        _check(isinstance(name, str) and name != "i" and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", name), path)
        _check(isinstance(spec, dict) and spec.get("type") in ("integer", "number")
               and spec.keys() <= {"type", "default", *_BOUNDS}, path)
        for key in _BOUNDS.keys() & spec.keys():
            _number(spec[key], path + "." + key)
        _check(name in schema["required"] or "default" in spec, path, "選填參數需要預設值")
        if "default" in spec:
            _value(spec["default"], spec, path + ".default")
    examples = manifest["examples"]
    _check(isinstance(examples, list) and 1 <= len(examples) <= 16, "examples")
    for example in examples:
        validate_inputs(manifest, example)


def _compile(manifest):
    """按白名單建立數值函式，限制深度和節點總數。參數只能來自數值字典。"""
    _schema(manifest)
    program = manifest["program"]
    _keys(program, "program", "vertex_count vertex face_count face")
    nodes = 0

    def expression(expr, path, indexed, depth=0):
        nonlocal nodes
        nodes += 1
        _limit(depth <= 24 and nodes <= 512, path)
        if isinstance(expr, str):
            _check(expr in manifest["inputs"]["properties"] or (indexed and expr == "i"), path, "未知數值參數")
            return operator.itemgetter(expr)
        if not isinstance(expr, list):
            literal = _number(expr, path)
            return lambda env: literal
        _check(expr and isinstance(expr[0], str), path)
        op = expr[0]
        if op in _UNARY:
            _check(len(expr) == 2, path)
            arg = expression(expr[1], path, indexed, depth + 1)
            return lambda env: _number(_UNARY[op](arg(env)), path)
        _check(op in _BINARY and len(expr) == 3, path, "運算子或參數數量不受支援")
        a, b = (expression(v, path, indexed, depth + 1) for v in expr[1:])
        return lambda env: _number(_BINARY[op](a(env), b(env)), path)

    kernels = []
    for kind, sizes in (("vertex", (3,)), ("face", (3, 4))):
        count = expression(program[kind + "_count"], "program." + kind + "_count", False)
        row = program[kind]
        _check(isinstance(row, list) and len(row) in sizes, "program." + kind)
        coords = [expression(x, f"program.{kind}[{i}]", True) for i, x in enumerate(row)]
        kernels.append((count, coords))
    return kernels, nodes


def validate(manifest: dict) -> None:
    _compile(manifest)


def _index(value, path):
    _check(int(value) == value, path, "數量與索引必須是整數")
    return int(value)


def _area(vertices, face):
    # 將四邊形沿 0-2 對角線拆成三角形。
    p = vertices[face[0]]
    vectors = [tuple(a - b for a, b in zip(vertices[idx], p)) for idx in face[1:]]
    total = 0.0
    for (a, b, c), (x, y, z) in zip(vectors, vectors[1:]):
        triangle = math.hypot(b*z-c*y, c*x-a*z, a*y-b*x) / 2
        _check(triangle > 0, "program.face", "不能產生零面積三角形")
        total += triangle
    return total


def evaluate(manifest: dict, inputs: dict) -> dict:
    ((vertex_count, xyz), (face_count, indices)), nodes = _compile(manifest)
    denied = set(manifest["permissions"]) - _PERMISSIONS
    denied.update(set(manifest["requires"]["capabilities"]) - {"mesh.create"})
    if denied:
        raise B3DError("PERMISSION_DENIED", "工具要求未授權的能力", {"denied": sorted(denied)})
    env = validate_inputs(manifest, inputs)
    try:
        nv = _index(vertex_count(env), "program.vertex_count")
        nf = _index(face_count(env), "program.face_count")
        _check(nv >= 3 and nf >= 1, "program", "需要至少三個頂點和一個面")
        _limit(nv <= 100000 and nf <= 100000 and nodes * max(nv, nf) <= 4000000, "program")
        vertices, faces = [], []
        for i in range(nv):
            env["i"] = i
            vertices.append([float(f(env)) for f in xyz])
        for i in range(nf):
            env["i"] = i
            face = [_index(f(env), "program.face") for f in indices]
            _check(min(face) >= 0 and max(face) < nv and len(set(face)) == len(face),
                   "program.face", "頂點索引超出範圍或重複")
            faces.append(face)
        area = math.fsum(_area(vertices, face) for face in faces)
        return {"vertices": vertices, "faces": faces, "area": area}
    except (ArithmeticError, ValueError) as exc:
        raise B3DError("INVALID_ARGUMENT", "網格運算超出定義域", {"path": "program"}) from exc
