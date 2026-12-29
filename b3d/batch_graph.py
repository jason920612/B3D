"""在建立工作項目前驗證整份批次，並固定各步驟的建置來源。"""

from graphlib import CycleError, TopologicalSorter

from . import B3DError


def _invalid(message, **details):
    raise B3DError("INVALID_ARGUMENT", message, details)


def _name(value):
    return isinstance(value, str) and bool(value.strip())


def _step(index, item):
    required = {"id", "operation", "targets", "parameters"}
    if not isinstance(item, dict) or not required <= item.keys() <= required | {"after"}:
        _invalid("批次步驟必須包含 id、operation、targets、parameters，另可指定 after。", index=index)
    step_id, op = item["id"], item["operation"]
    if not _name(step_id):
        _invalid("步驟 id 必須是非空字串。", index=index)
    targets, params, after = item["targets"], item["parameters"], item.get("after", [])
    if not isinstance(targets, list) or len(targets) != 1 or not _name(targets[0]):
        _invalid("每個步驟需要一個確切目標。", step_id=step_id)
    if not isinstance(params, dict):
        _invalid("parameters 必須是物件。", step_id=step_id)
    if (not isinstance(after, list) or not all(map(_name, after))
            or len(set(after)) != len(after)):
        _invalid("after 必須是不重複的步驟 id 陣列。", step_id=step_id)
    target = targets[0]
    if op == "world.build":
        if params.keys() != {"plan_id"} or not _name(params["plan_id"]):
            _invalid("world.build 僅接受必填的 plan_id。", step_id=step_id)
        world_id = target
    elif op == "view.capture":
        world_id = target.removesuffix("_main")
        if target == world_id or not _name(world_id):
            _invalid("view.capture 目標須為世界的主場景 ID。", step_id=step_id)
        angle = params.get("angle", "perspective")
        if not params.keys() <= {"angle"} or angle not in ("perspective", "front", "top"):
            _invalid("view.capture 只接受 angle 設為 perspective、front 或 top。", step_id=step_id)
        params = {"angle": angle}
    else:
        _invalid("批次僅支援 world.build 與 view.capture。", step_id=step_id)
    return {**item, "world_id": world_id, "targets": [target],
            "parameters": dict(params), "after": list(after)}


def normalize(steps: list) -> list[dict]:
    """回傳上游先行的步驟副本。拍攝必須直接讀取同一批次的建置結果。"""
    if not isinstance(steps, list) or not steps:
        _invalid("steps 必須是非空陣列。")
    by_id, builds = {}, {}
    graph = TopologicalSorter()
    for index, item in enumerate(steps):
        step = _step(index, item)
        step_id, world_id = step["id"], step["world_id"]
        if step_id in by_id:
            _invalid("批次步驟 id 重複。", step_id=step_id)
        if step["operation"] == "world.build":
            if world_id in builds:
                _invalid("同一世界只能建置一次。", world_id=world_id,
                         steps=[builds[world_id], step_id])
            builds[world_id] = step_id
        by_id[step_id] = step
        graph.add(step_id)

    for step_id, step in by_id.items():
        for parent in step["after"]:
            if parent not in by_id:
                _invalid("找不到指定的上游步驟。", step_id=step_id, dependency=parent)
        graph.add(step_id, *step["after"])
        source = builds.get(step["world_id"])
        if step["operation"] == "view.capture" and source not in step["after"]:
            _invalid("拍攝必須在 after 直接列出該世界的建置步驟。",
                     step_id=step_id, world_id=step["world_id"], required_step=source)
        step["plan_id"] = by_id[source]["parameters"]["plan_id"]
    try:
        return [by_id[step_id] for step_id in graph.static_order()]
    except CycleError as exc:
        _invalid("批次相依關係存在循環。", cycle=exc.args[1])
