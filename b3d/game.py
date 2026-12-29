"""透過標準串流接駁原生宿主，執行身分繼承本機使用者。"""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from . import B3DError, m3cli, store
from .cli import decode

_ROOT = Path(__file__).resolve().parents[1] / ".runtime"
_HOSTS = {name: _ROOT / name / "build" / "b3d-game.exe" for name in ("game", "m7", "m6")}
BINARY = next((path for path in _HOSTS.values() if path.is_file()), _HOSTS["m6"])


def runtime_binary(operation=None):
    runtime = m3cli.COMMANDS.get(operation, {}).get("runtime", "m6")
    if runtime == "python":
        return None
    if runtime == "m6" or (runtime == "m7" and BINARY == _HOSTS["game"]):
        return BINARY
    return _HOSTS[runtime]


def _request_binary(request):
    operation, params = request["operation"], request["parameters"]
    if operation in ("game.render.capture", "game.render.window", "game.render.inspect"):
        from .game_commands_m7 import LIT_PLANES
        if (params.keys() & {"manifest_digest", "profile", "lighting", "environment", "pixel", "view_index"}
                or params.get("shading") == "lit" or set(params.get("planes", ())) & set(LIT_PLANES)):
            return _HOSTS["game"]
    return runtime_binary(operation)


def _require(path):
    if path is not None and not path.is_file():
        raise B3DError("CAPABILITY_UNAVAILABLE", f"找不到遊戲執行檔 {path}，請先建置對應的原生宿主。")


def _invoke(args, payload=None, timeout=None, *, binary=None):
    binary = binary or BINARY
    _require(binary)
    try:
        completed = subprocess.run(
            [str(binary), *args], cwd=binary.parent, capture_output=True,
            input=payload if payload is not None else b"", timeout=timeout,
        )
    except PermissionError as exc:
        raise B3DError("PERMISSION_DENIED", "目前使用者無法執行原生宿主。") from exc
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise B3DError("CAPABILITY_UNAVAILABLE", "無法啟動或連接原生宿主。") from exc
    try:
        return completed.returncode, decode(completed.stdout)
    except (ValueError, RecursionError, B3DError) as exc:
        raise B3DError("WORKER_LOST", "原生程序未傳回完整 JSON，請查詢實例最新狀態。",
                       {"exit_code": completed.returncode}) from exc


def capabilities(operation=None):
    """反射表僅供探索，驗證操作時不啟動其他程序。"""
    binary = runtime_binary(operation)
    if binary is None:
        return {"available": True, "runtime": "python"}
    try:
        code, registry = _invoke(["--registry"], timeout=10, binary=binary)
        if code or not isinstance(registry, (dict, list)):
            raise B3DError("CAPABILITY_UNAVAILABLE", "無法讀取遊戲型別登錄表。")
    except B3DError as exc:
        return {"available": False, "reason": str(exc), "code": exc.code}
    return {"available": True, "registry": registry, "fixtures": ["counter"]}


def _scope(root, branch):
    root = root.resolve()
    # 分支名稱是邏輯識別，絕不將呼叫者提供的字串當作子目錄。
    path = root / ".b3d" / "game" / sha256(branch.encode("utf-8")).hexdigest()
    if path.resolve() != path:
        raise B3DError("PERMISSION_DENIED", "遊戲資料路徑不可透過連結改指其他目錄。")
    with closing(store.connect(root)) as db:
        workspace_id = db.execute("SELECT workspace_id FROM workspace WHERE singleton=1").fetchone()[0]
    return path, workspace_id


def data_root(root: Path, branch: str) -> Path:
    return _scope(root, branch)[0]


def execute(root: Path, request: dict) -> dict:
    handler = m3cli.COMMANDS[request["operation"]].get("handler")
    return (handler or execute_native)(root, request)


def execute_native(root: Path, request: dict) -> dict:
    branch = request.get("branch", "main")
    if request["operation"] == "game.render.probe":
        with TemporaryDirectory(prefix="b3d-probe-") as tmp:
            return _send(Path(tmp), {**request, "workspace": "probe", "branch": branch})
    path, workspace_id = _scope(root, branch)
    return _send(path, {**request, "workspace": workspace_id, "branch": branch})


def _send(path, envelope):
    payload = json.dumps(envelope, allow_nan=False, separators=(",", ":")).encode("ascii") + b"\n"
    binary = _request_binary(envelope)
    kwargs = {} if binary == BINARY else {"binary": binary}
    code, reply = _invoke(["--root", str(path)], payload, **kwargs)
    if (isinstance(reply, dict) and reply.get("protocol") == "1.0"
            and reply.get("request_id") == envelope["request_id"]):
        if reply.get("success") is True and code == 0 and isinstance(reply.get("result"), dict):
            return reply["result"]
        error = reply.get("error")
        if (reply.get("success") is False and isinstance(error, dict)
                and isinstance(error.get("code"), str) and isinstance(error.get("message"), str)
                and isinstance(error.get("details"), dict) and type(error.get("retryable")) is bool):
            raise B3DError(error["code"], error["message"], error["details"], error["retryable"])
    raise B3DError("EXECUTION_FAILED", "原生回覆與請求不符，請查詢實例最新狀態。", {"exit_code": code})


def dispatch(root: Path, request: dict) -> dict:
    asynchronous = request.get("options", {}).get("async")
    if asynchronous or m3cli.COMMANDS[request["operation"]].get("persistent"):
        from . import game_jobs
        _require(_request_binary(request))
        return game_jobs.submit(root, request, inline=not asynchronous)
    return execute(root, request)
