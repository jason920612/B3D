"""B3D CLI. All transports enter the same validation and dispatch path."""
import argparse
import json
import math
import re
from pathlib import Path
import sys
from uuid import uuid4

from . import B3DError
from . import m3cli
from .discovery import DISCOVERY, GROUPS, MULTI, OPTIONAL_TARGET, SUBGROUPS, TEXT, command, describe, discover


EXIT = {
    "INVALID_ARGUMENT": 2, "UNSUPPORTED_PROTOCOL": 2, "EMPTY_TARGET": 2,
    "NOT_FOUND": 3, "CAPABILITY_UNAVAILABLE": 3, "MISSING_DEPENDENCY": 3, "PERMISSION_DENIED": 4,
    "REVISION_CONFLICT": 5, "PLAN_EXPIRED": 5, "IDEMPOTENCY_CONFLICT": 5,
    "RESOURCE_EXHAUSTED": 6, "WORKER_LOST": 6, "WAIT_TIMEOUT": 6,
    "EXECUTION_FAILED": 7, "CANCELLED": 7, "PARTIAL": 8,
}


def invalid(message, **details):
    raise B3DError("INVALID_ARGUMENT", message, details)


def unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            invalid(f"重複的 JSON 欄位 {key}")
        obj[key] = value
    return obj


def finite(token):
    value = float(token)
    if not math.isfinite(value):
        invalid("拒絕非有限數字")
    return value


def decode(data):
    if isinstance(data, bytes):
        data = data.decode("utf-8-sig")
    return json.loads(data, object_pairs_hook=unique, parse_constant=finite, parse_float=finite)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        invalid(message, help="b3d help")


def flag_value(raw, schema):
    kind = schema.get("type")
    if kind == "string":
        return raw
    if not kind and "enum" in schema and all(isinstance(i, str) for i in schema["enum"]):
        return raw
    if (isinstance(kind, list) and "string" in kind) or not kind:
        try:
            return decode(raw)
        except ValueError:
            return raw
    return decode(raw)


def parse_flags(args, request_id):
    # --version is a flag only when used alone. asset link accepts --version VALUE.
    if args == ["--version"]:
        args = ["version"]
    parser = Parser(add_help=False, allow_abbrev=False, argument_default=argparse.SUPPRESS)
    parser.add_argument("words", nargs="*")
    common = {"workspace", "branch", "base-revision", "plan-id", "idempotency-key", "path",
              "target", "scene", "angle", "mode", "engine", "file", "actor", "object", "field",
              "value", "choice", "conflict-id", "edit-id", "steps", "limit", "cursor", "plan-ids",
              "slots", "ram-mb", "cpu-threads", "object-id", "version", "color", "set"}
    switches = {"async", "atomic", "stdin", "stream"}
    for flag in sorted(common):
        parser.add_argument("--" + flag, action="append")
    for flag in sorted(switches):
        parser.add_argument("--" + flag, action="store_true")
    extras = {}
    for name in m3cli.COMMANDS:
        for key, parameter in m3cli.parameters(name).items():
            if parameter.get("type") == "boolean":
                extras[key] = dict(nargs="?", const="true")
            else:
                extras.setdefault(key, {})
    for key, keywords in extras.items():
        flag = key.replace("_", "-")
        if flag not in common and flag not in switches:
            parser.add_argument("--" + flag, action="append", **keywords)
    parser.add_argument("-h", "--help", action="store_true")
    p = vars(parser.parse_intermixed_args(args))
    words = p.pop("words", [])
    assignments = p.pop("set", [])
    targets = p.pop("target", [])
    plans = p.pop("plan_id", [])
    for key, value in p.items():
        if isinstance(value, list):
            if len(value) != 1:
                invalid(f"不可重複指定 --{key.replace('_', '-')}")
            p[key] = value[0]
    if plans:
        if "plan_ids" in p:
            invalid("--plan-id 和 --plan-ids 不可同時使用")
        if len(plans) == 1:
            p["plan_id"] = plans[0]
        else:
            p["plan_ids"] = plans
    if p.pop("help", False):
        words = ["help"] + words
    first = words.pop(0) if words else "help"
    if first == "execute":
        if words or assignments or targets or set(p) not in ({"file"}, {"stdin"}):
            invalid("execute 請單獨指定 --file、--stdin 或 --stream")
        return decode(Path(p["file"]).read_bytes() if "file" in p else input_stream().read())
    if first in GROUPS:
        if not words:
            first, words = "help", [first]
        else:
            first += "." + words.pop(0)
    while first in SUBGROUPS:
        if not words:
            first, words = "help", [first]
            break
        else:
            first += "." + words.pop(0)
    op = first
    spec = command(op)
    req = {"protocol": "1.0", "request_id": request_id, "operation": op, "parameters": p}
    for key in ("branch", "workspace", "base_revision"):
        if key in p:
            req[key] = p.pop(key)
    props = m3cli.parameters(op) if op in m3cli.COMMANDS else {}
    if op in m3cli.COMMANDS:
        positional = m3cli.COMMANDS[op].get("positional")
        if positional and words:
            if positional in p:
                invalid(f"重複的參數 {positional}")
            p[positional] = words.pop(0)
        if "target" in props and targets:
            if len(targets) != 1:
                invalid("此操作接受一個 --target 參數，場景識別碼請用 --scene 指定")
            p["target"] = targets.pop()
        for key in props.keys() & p.keys():
            p[key] = flag_value(p[key], props[key])
    for key in ("slots", "ram_mb", "cpu_threads", "limit", "steps", "plan_ids"):
        if key not in props and key in p and isinstance(p[key], str):
            p[key] = decode(p[key])
    if op == "collab.edit" and "value" in p:
        if p.get("field") != "facade" or p["value"].startswith('"'):
            p["value"] = decode(p["value"])
    opts = {key: p.pop(key) for key in ("async", "atomic", "idempotency_key", "limit", "cursor")
            if key in p and key not in props}
    if opts:
        req["options"] = opts
    if op == "batch.run" and "file" in p:
        if set(p) != {"file"} or assignments:
            invalid("batch run --file 不可與 --steps 或其他步驟參數重複使用")
        req["parameters"] = decode(Path(p.pop("file")).read_bytes())
    if assignments:
        p["set"] = {}
        for arg in assignments:
            key, sep, value = arg.partition("=")
            if not sep or not key or key in p["set"]:
                invalid("每個 --set 必須為唯一的 NAME=JSON", argument=arg)
            p["set"][key] = decode(value)
    if spec.target == "scene" and "scene" in p and not (op.startswith("game.") and "scene" in props):
        targets.append(p.pop("scene"))
    if spec.target and words:
        if targets:
            invalid("請使用位置參數或重複 --target 來指定目標，不可混用")
        targets.extend(words)
        words.clear()
    if targets:
        req["targets"] = targets
    if op in ("help", "schema", "examples") and words:
        p["topic"] = ".".join(words)
        words.clear()
    elif op == "search" and words:
        p["query"] = words.pop(0)
    elif op == "workspace.init" and words:
        p["name"] = words.pop(0)
    elif "task_id" in spec.required and words:
        p["task_id"] = words.pop(0)
    if words:
        invalid("多餘的指令參數", arguments=words, schema=op)
    return req


def validate_value(value, spec, path):
    kind = spec.get("type")
    if "enum" in spec and value not in spec["enum"]:
        invalid(f"{path} 不符合輸入規格", expected=spec)
    if "const" in spec and (type(value) is not type(spec["const"]) or value != spec["const"]):
        invalid(f"{path} 不符合輸入規格", expected=spec)
    if kind is None:
        return
    if isinstance(kind, list):
        actual = m3cli.infer(value)["type"]
        if actual == "integer" and "number" in kind:
            actual = "number"
        if actual not in kind:
            invalid(f"{path} 不符合輸入規格", expected=spec)
        kind = actual
    if kind == "array":
        if not isinstance(value, list) or not spec.get("minItems", 0) <= len(value) <= spec.get("maxItems", math.inf):
            invalid(f"{path} 的陣列長度或類型不符")
        for i, element in enumerate(value):
            validate_value(element, spec.get("items", {}), f"{path}[{i}]")
        if spec.get("uniqueItems") and len(value) != len({json.dumps(x, sort_keys=True) for x in value}):
            invalid(f"{path} 含重複項目")
        return
    if kind == "object":
        if not isinstance(value, dict):
            invalid(f"{path} 必須為物件")
        props = spec.get("properties", {})
        extra = spec.get("additionalProperties", True)
        unknown = sorted(value.keys() - props.keys()) if extra is False else []
        missing = sorted(set(spec.get("required", [])) - value.keys())
        if missing or unknown:
            invalid(f"{path} 欄位不符", missing=missing, unknown=unknown)
        for k, v in value.items():
            validate_value(v, props.get(k, extra if isinstance(extra, dict) else {}), f"{path}.{k}")
        return
    if kind == "string":
        ok = isinstance(value, str) and bool(value) and "\0" not in value
        if ok:
            value.encode("utf-8")
            if "pattern" in spec:
                ok = re.fullmatch(spec["pattern"], value) is not None
    elif kind == "boolean":
        ok = isinstance(value, bool)
    elif kind in ("integer", "number"):
        types = (int,) if kind == "integer" else (float, int)
        ok = type(value) in types and spec.get("minimum", -math.inf) <= value <= spec.get("maximum", math.inf)
    elif kind == "null":
        ok = value is None
    else:
        ok = False
    if not ok:
        invalid(f"{path} 不符合輸入規格", expected=spec)


def validate(req):
    if not isinstance(req, dict):
        invalid("請提供一個請求物件")
    fields = {"protocol", "request_id", "operation", "parameters", "workspace", "branch",
              "base_revision", "options", "targets"}
    if req.keys() - fields:
        invalid("未知的請求欄位", unknown=sorted(req.keys() - fields))
    if "protocol" not in req:
        invalid("缺少 protocol")
    if req["protocol"] != "1.0":
        raise B3DError("UNSUPPORTED_PROTOCOL", "只支援 1.0", {"supported": ["1.0"]})
    for key in ("request_id", "operation", "workspace", "branch", "base_revision"):
        if key in req or key in ("request_id", "operation"):
            validate_value(req.get(key), TEXT, key)
    op = req["operation"]
    spec = describe(op)
    try:
        if spec["target"]["count"]:
            targets = req.get("targets", [])
            target_schema = {"type": "array", "minItems": int(op not in OPTIONAL_TARGET or "targets" in req),
                             "uniqueItems": True, "items": TEXT}
            if op not in MULTI:
                target_schema["maxItems"] = 1
            validate_value(targets, target_schema, "targets")
        elif "targets" in req:
            invalid("此操作不接受 targets")
        if "base_revision" in req and spec["base_revision"] == "forbidden":
            invalid("此操作不接受 base_revision")
        if "base_revision" not in req and spec["base_revision"] == "required":
            invalid("請指定 --base-revision")
        validate_value(req.get("parameters"), spec["parameters"], "parameters")
        validate_value(req.get("options", {}), spec["options"], "options")
        params = req["parameters"]
        check = m3cli.COMMANDS.get(op, {}).get("validate_request")
        if check:
            check(req)
        game_task = op in {"task.get", "task.cancel", "task.retry"} and params["task_id"].startswith("game_")
        if req.get("branch", "main") != "main" and not (op.startswith("game.") or game_task):
            raise B3DError("CAPABILITY_UNAVAILABLE", "此操作目前只支援 main 分支")
        if op == "game.runtime.create" and ("fixture" in params) == ("artifact_id" in params):
            invalid("請提供 fixture 或 artifact_id 其中一項")
        if op == "game.runtime.step" and "catchup_budget" in params and not params.get("realtime"):
            invalid("catchup_budget 只能在 realtime=true 時指定")
        if op == "game.replay.verify" and params.get("mode") == "tolerance":
            if not {"abs_tol", "rel_tol"} <= params.keys():
                invalid("容差重播必須同時提供 abs_tol 和 rel_tol")
        if op == "capabilities" and "engine" in params and "scene" in params:
            invalid("請選擇 --scene 或 --engine 查詢，兩者不可同時指定")
        if op == "engine.source":
            if sum(bool(params.get(k)) for k in ("read", "apply", "export", "diff")) > 1:
                invalid("來源操作只能選擇 read、apply、export、diff 其中之一")
            if "apply" in params and ("base" not in params or params.get("engine", "official") == "official"):
                invalid("套用補丁須指定獨立工作樹與 --base 來源摘要")
        if op == "collab.edit":
            value_spec = ({"type": "string", "pattern": "^(blue|brick|#[0-9A-Fa-f]{6})$"}
                          if params["field"] == "facade" else {"type": "number", "minimum": 0.001, "maximum": 1000})
            validate_value(params["value"], value_spec, "parameters.value")
        if op == "world.build":
            if len(params) != 1 or len(params.get("plan_ids", [None])) != len(targets):
                invalid("請為每個世界依序指定一個計畫")
            if len(targets) == 1 and "plan_id" in params and req.get("options", {}).get("atomic") is False:
                invalid("單一世界僅支援原子提交")
        if op == "batch.run":
            for i, step in enumerate(params["steps"]):
                validate_value(step["parameters"], describe(step["operation"])["parameters"],
                               f"parameters.steps[{i}].parameters")
                if step["operation"] == "world.build" and set(step["parameters"]) != {"plan_id"}:
                    invalid("批次建置步驟只接受一個 plan_id", index=i)
    except B3DError as exc:
        exc.details.update(schema=op, usage=spec["usage"])
        raise
    if op == "workspace.init":
        req["parameters"].setdefault("path", req.get("workspace", "."))


def input_stream():
    return getattr(sys.stdin, "buffer", sys.stdin)


def write(text):
    if hasattr(sys.stdout, "buffer"):
        sys.stdout.buffer.write((text + "\n").encode("utf-8", "backslashreplace"))
        sys.stdout.buffer.flush()
    else:
        print(text, flush=True)


def run(args, as_json, line=None, number=None):
    request_id = "req_" + uuid4().hex
    try:
        req = parse_flags(args, request_id) if number is None else decode(line)
        if isinstance(req, dict) and isinstance(req.get("request_id"), str) and req["request_id"]:
            request_id = req["request_id"]
        validate(req)
        if req["operation"] in DISCOVERY:
            result = discover(req)
        else:
            from .core import dispatch
            result = dispatch(req)
        packet = {"protocol": "1.0", "request_id": request_id, "success": True, "result": result}
        if as_json:
            write(json.dumps(packet, ensure_ascii=False, allow_nan=False))
        elif req["operation"] == "version":
            write(f"B3D {result['version']}")
        elif req["operation"] == "doctor":
            from .m5cli import format_report
            write(format_report(result))
        elif req["operation"] == "help" and "operations" in result:
            write(f"B3D {result['version']}   {result['workspace']}")
            for item in result["operations"]:
                write(f"  {item['usage']}   {item['description']}")
            write(result["transport"] + "\n" + result["flags"])
        else:
            write(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
        return 0
    except B3DError as exc:
        err = exc
    except (ValueError, RecursionError) as exc:
        err = B3DError("INVALID_ARGUMENT", f"無效輸入 {exc}")
    except FileNotFoundError as exc:
        err = B3DError("NOT_FOUND", str(exc))
    except PermissionError as exc:
        err = B3DError("PERMISSION_DENIED", str(exc))
    except Exception as exc:
        err = B3DError("EXECUTION_FAILED", str(exc) or type(exc).__name__)
    details = dict(err.details)
    if number is not None:
        details["line"] = number
    error = {"code": err.code, "message": err.message, "retryable": err.retryable, "details": details}
    if as_json:
        write(json.dumps({"protocol": "1.0", "request_id": request_id, "success": False, "error": error},
                         ensure_ascii=False, default=str))
    else:
        print(f"{err.code}: {err.message} {json.dumps(details, default=str)}", file=sys.stderr)
    return EXIT.get(err.code, 7)


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in args
    args = [arg for arg in args if arg != "--json"]
    if args != ["execute", "--stream"]:
        return run(args, as_json)
    first_error = 0
    succeeded = False
    for number, line in enumerate(input_stream(), 1):
        code = run([], True, line, number)
        first_error = first_error or code
        succeeded |= code == 0
    return 8 if succeeded and first_error else first_error
