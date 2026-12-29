"""M07-A05。在同一模擬快照的分支重播事件，比對受控裝置故障前後的結果。"""

import hashlib
import json


PLANES = ("scene_linear", "color", "depth_m", "normal_world", "instance_id")


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def published(session, manifest, added):
    index = session.root / manifest["manifest_path"]
    require(added == {index.parent}, "復原應恰好發布一份清單")
    stored = json.loads(index.read_bytes())
    require(stored["planes"] == manifest["planes"] and
            stored["generation"] == manifest["generation"], "磁碟清單與查詢結果不符")
    require(set(stored["planes"]) == set(PLANES), "復原未發布完整五平面")
    digests = {}
    for name, artifact in stored["planes"].items():
        path = session.root / artifact["path"]
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        require(path.parent == index.parent and len(data) == artifact["bytes"] > 0 and
                digest == artifact["digest"].removeprefix("sha256:"), f"{name} 資料不完整")
        digests[name] = digest
    return digests


def capture(session, view, phase, fail):
    params = dict(backend=session.backend, debug=session.debug, views=[view],
                  width=256, height=256, planes=list(PLANES))
    if phase:
        params.update(inject_fault=phase, fail_rebuild=fail)
    directory = session.root / "render" / "views"
    before = set(directory.glob("*"))
    reply = session.call("game.render.capture", params, error="WORKER_LOST" if fail else None)
    if fail:
        reply = reply["details"]
        require(reply["reason"] == "device_lost", "重建失敗原因錯誤")
    result = session.call("game.render.inspect", {"task_id": reply["task_id"]})
    item, = result["items"]
    attempts = item["attempts"]
    require(result["metrics"]["rebuilds"] == int(bool(phase)) and
            len(attempts) == 1 + int(bool(phase)), "重建或嘗試次數錯誤")
    if phase:
        first, retry = attempts
        require(first["status"] == "failed" and first["reason"] == "device_lost" and
                first["phase"] == phase and first["injected"] is True and first["retired"] is True,
                f"{phase} 未依注入條件停用舊裝置")
        require(retry["generation"] == first["generation"] + 1, "重建沿用舊裝置世代")
    added = set(directory.glob("*")) - before
    last = attempts[-1]
    if fail:
        require(last["status"] == item["status"] == "failed" and
                last["phase"] == "rebuild" and last["injected"] is True and
                last["reason"] == "device_lost" and item["error"]["code"] == "WORKER_LOST",
                "重建失敗後未終止")
        require(not added and not item.get("manifest"), "重建失敗卻留下發布資料")
        planes = None
    else:
        require(last["status"] == item["status"] == "succeeded" and
                item["manifest"]["generation"] == last["generation"], "發布的裝置世代錯誤")
        planes = published(session, item["manifest"], added)
    return {"phase": phase, "fail_rebuild": fail, "task_id": reply["task_id"],
            "attempts": attempts, "plane_sha256": planes}


def run(session):
    def one(operation, target, **params):
        item, = session.call("game." + operation, params, targets=[target])["items"]
        return item

    snapshot = one("snapshot.save", session.view["instance_id"], tick=0)["snapshot_id"]
    cases = [(None, False)] + [(phase, fail) for phase in ("submit", "wait", "readback")
                              for fail in (False, True)]
    results = []
    for phase, fail in cases:
        instance = one("snapshot.restore", snapshot)["instance_id"]
        start = one("runtime.step", instance, expected_tick=0, ticks=3, inputs=[
            {"tick": 2, "source": "ai", "sequence": 1, "target": "counter", "add": 7}])
        view = dict(world_id=session.view["world_id"], instance_id=instance,
                    camera_id="main", tick=start["tick"])
        record = capture(session, view, phase, fail)
        current = one("runtime.inspect", instance)
        require(current["digest"] == start["digest"], "渲染改寫了模擬狀態")
        end = one("runtime.step", instance, expected_tick=3, ticks=4, inputs=[
            {"tick": 5, "source": "ai", "sequence": 2, "target": "counter", "add": 11}])
        require(end["tick"] == 7 and end["counter"] == 25, "未完成同一輸入事件流")
        record.update(instance_id=instance, before_digest=start["digest"], after_digest=end["digest"])
        if results:
            baseline = results[0]
            require(start["digest"] == baseline["before_digest"] and
                    end["digest"] == baseline["after_digest"], f"{phase} 模擬偏離對照組")
            require(fail or record["plane_sha256"] == baseline["plane_sha256"],
                    f"{phase} 重建後畫面偏離對照組")
        results.append(record)
    return {"snapshot_id": snapshot, "control": results[0], "injected": results[1:],
            "driver_failure": "not_tested", "stale_handle_test": "graph7_test"}
