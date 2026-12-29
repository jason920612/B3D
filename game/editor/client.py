"""兩個 GUI 共用的純標準庫用戶端。所有發佈都走 CLI 驗證與權限。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]


def failure(code, message):
    return {"success": False, "error": {"code": code, "message": str(message), "details": {}}}


class Client:
    def __init__(self, config):
        self.config = config
        self._lock = threading.Lock()
        self._registry = {}
        actions = config.get("actions")
        if actions is None:
            reply = self.run("game.editor.actions", [], {})
            if not reply.get("success"):
                raise RuntimeError(reply["error"]["message"])
            actions = reply["result"]["items"]
        self.actions = actions
        self._registry = {row["operation"]: row for row in actions}

    def request(self, operation, targets, parameters, base_revision=None, options=None):
        spec = self._registry.get(operation, {})
        packet = {"protocol": "1.0", "request_id": "gui_" + uuid4().hex,
                  "workspace": str(self.config["workspace"]), "branch": self.config.get("branch", "main"),
                  "operation": operation, "parameters": parameters}
        if targets:
            packet["targets"] = targets
        if base_revision is None and spec.get("base_revision") == "required":
            base_revision = self.config.get("revision")
        if base_revision:
            packet["base_revision"] = base_revision
        opts = dict(options or {})
        if spec.get("persistent") or operation == "game.net.transfer":
            opts.setdefault("idempotency_key", packet["request_id"])
        if opts:
            packet["options"] = opts
        return packet

    def _log(self, record):
        folder = self.config.get("journal")
        if folder:
            path = Path(folder) / (self.config.get("surface", "cli") + ".jsonl")
            with self._lock, path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
                stream.flush()
                os.fsync(stream.fileno())

    def run(self, operation, targets, parameters, base_revision=None, options=None):
        bootstrap = operation in ("game.editor.actions", "game.editor.attach")
        if not operation.startswith("game.") or not bootstrap and operation not in self._registry:
            return failure("INVALID_ARGUMENT", "此操作未登錄")
        packet = self.request(operation, targets, parameters, base_revision, options)
        try:
            self._log({"request": packet})
            env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
            env.pop("PYTHONHOME", None)
            proc = subprocess.run([self.config.get("python", sys.executable), "-m", "b3d",
                                   "execute", "--stdin", "--json"], cwd=ROOT, env=env,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                  input=json.dumps(packet, allow_nan=False).encode(), capture_output=True)
            if not proc.stdout:
                return failure("WORKER_LOST", proc.stderr.decode("utf-8", "replace")[-1500:])
            reply = json.loads(proc.stdout)
            if reply.get("request_id") != packet["request_id"]:
                return failure("WORKER_LOST", "請求識別碼不符")
            try:
                self._log({"response": reply})
            except OSError as exc:
                reply["journal_error"] = str(exc)
            return reply
        except (OSError, ValueError) as exc:
            return failure("WORKER_LOST", exc)

    def checkpoint(self, changes, world_id=None, **state):
        targets = [sid for w, sid in zip(self.config["targets"], self.config["editor_session_ids"])
                   if world_id is None or world_id == w]
        return self.run("game.editor.checkpoint", targets, {"changes": changes, **state})

    def scene(self, world_id, scene_id=None):
        reply = self.run("game.editor.scene", [world_id], {"scene_id": scene_id} if scene_id else {})
        items = reply.get("result", {}).get("items", [])
        return items[0] if items else {}
