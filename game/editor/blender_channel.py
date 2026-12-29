"""附屬視窗和 Blender 的單向事件匣，不傳可執行操作。"""
import json
from pathlib import Path
from time import time_ns
from uuid import uuid4


def write(path, data):
    tmp = path.with_suffix("." + uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf8")
    tmp.replace(path)


def send(config, event, data):
    if event not in {"selection", "error"}:
        raise ValueError(event)
    if directory := config.get("blender_bridge"):
        write(Path(directory) / f"{time_ns()}-{uuid4().hex}.event",
              dict(event=event, data=data))


if __name__ == "__main__":
    # 由 Blender 啟動原生 Python，執行期間不存取 bpy。
    import sys
    folder = Path(sys.argv[1])
    try:
        from client import Client
        payload = json.loads((folder / "input.json").read_text(encoding="utf8"))
        client = Client(payload["config"])
        if payload["job"] == "checkpoint":
            result = client.checkpoint(payload["changes"], payload["args"][1][0])
        else:
            result = client.run(*payload["args"])
        write(folder / "output.json", dict(reply=result, config=client.config))
    except Exception as exc:
        write(folder / "output.json", dict(reply={"success": False,
              "error": {"code": "EDITOR_CLIENT_ERROR", "message": str(exc)}}))
