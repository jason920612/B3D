"""M1 城市算子。先驗證固定的城市圖，再依分區與輸入變更求值。"""
import copy
import hashlib
import json
import re
import sys
from collections import defaultdict

from . import B3DError


_LINKS = {
    "lots": {"population": {"param": "population"}},
    "roads": {"lots": {"from": "lots.plots"}},
    "homes": {"lots": {"from": "lots.plots"}},
    "people": {"distribution": {"from": "lots.residents"}},
    "traffic": {"streets": {"from": "roads.network"}, "agents": {"from": "people.agents"}},
    "sun": {"elevation": {"param": "sun_angle"}},
}
_OUTPUTS = {
    "streets": {"from": "roads.network"},
    "buildings": {"from": "homes.instances"},
    "residents": {"from": "people.agents"},
    "motion": {"from": "traffic.tracks"},
    "lighting": {"from": "sun.light"},
}
LOCK = {
    "format_version": "1.0",
    "operators": {key: f"city.{key}@1.0.0" for key in _LINKS},
    "assets": {
        key: {"id": f"facade-{key}", "revision": f"{key}-v1", "type": "material"}
        for key in ("brick", "blue")
    },
}


def _require(ok, path, message="格式或值不符城市算子契約", **details):
    if not ok:
        raise B3DError("INVALID_ARGUMENT", f"{path}: {message}", {"path": path, **details})


def _keys(value, path, expected):
    _require(isinstance(value, dict), path, "需要物件")
    expected = set(expected.split()) if isinstance(expected, str) else set(expected)
    _require(set(value) == expected, path, "欄位不相符",
             missing=sorted(expected - value.keys()), unknown=sorted(value.keys() - expected))


def _identifier(value, path):
    _require(isinstance(value, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", value), path)


def _number(x):
    return type(x) in (float, int) and abs(x) <= sys.float_info.max


def _pair(value):
    return isinstance(value, list) and len(value) == 2 and all(type(v) is int for v in value)


def _asset(ref, path):
    _keys(ref, path, "asset")
    _require(isinstance(ref["asset"], str) and ref["asset"] in LOCK["assets"], path)
    return ref["asset"]


def _validate(source):
    _keys(source, "world", "format_version id seed space timeline parameters assets nodes outputs overrides")
    _require(source["format_version"] == "1.0", "format_version")
    _identifier(source["id"], "id")
    _require(type(source["seed"]) is int and 0 <= source["seed"] < 2**32, "seed")
    space = source["space"]
    _keys(space, "space", "unit up tile_size tiles")
    _require(space["unit"] == "m" and space["up"] == "Z", "space")
    _require(_number(space["tile_size"]) and space["tile_size"] > 0, "space.tile_size")
    _require(isinstance(space["tiles"], list) and space["tiles"], "space.tiles")
    names, coords = set(), set()
    for i, tile in enumerate(space["tiles"]):
        path = f"space.tiles[{i}]"
        _keys(tile, path, "id xy")
        _identifier(tile["id"], path + ".id")
        _require(tile["id"] not in names, path + ".id", "分區 ID 重複")
        _require(_pair(tile["xy"]) and tuple(tile["xy"]) not in coords, path + ".xy")
        try:
            valid = all(_number((abs(v) + 1.0) * space["tile_size"]) for v in tile["xy"])
        except OverflowError:
            valid = False
        _require(valid, path + ".xy", "座標超出可表示範圍")
        names.add(tile["id"])
        coords.add(tuple(tile["xy"]))
    time = source["timeline"]
    _keys(time, "timeline", "fps start end checkpoint_every")
    _require(_pair(time["fps"]) and min(time["fps"]) > 0, "timeline.fps")
    for key in ("start", "end", "checkpoint_every"):
        _require(type(time[key]) is int, f"timeline.{key}")
    _require(time["start"] <= time["end"] and time["checkpoint_every"] > 0, "timeline")
    _keys(source["parameters"], "parameters", "population sun_angle")
    for key, kind, unit in [("population", "integer", "person"), ("sun_angle", "number", "deg")]:
        p = source["parameters"][key]
        path = f"parameters.{key}"
        _keys(p, path, "type unit min max value")
        _require(p["type"] == kind and p["unit"] == unit, path)
        for attr in ("min", "max", "value"):
            val = p[attr]
            _require(type(val) is int if kind == "integer" else _number(val), f"{path}.{attr}")
        _require(0 <= p["value"] and p["min"] <= p["value"] <= p["max"]
                 and (key != "sun_angle" or p["value"] <= 90), path + ".value", "參數超出範圍")

    nodes = {}
    _require(isinstance(source["nodes"], list), "nodes")
    for i, node in enumerate(source["nodes"]):
        path = f"nodes[{i}]"
        _keys(node, path, "id op scope inputs")
        key = node["id"]
        _identifier(key, path + ".id")
        _require(key in _LINKS and key not in nodes, path + ".id", "不支援或重複的節點")
        _require(node["scope"] == ("world" if key == "sun" else "tile"), path + ".scope")
        nodes[key] = node
    _require(isinstance(source["assets"], dict), "assets")
    missing = [f"nodes.{k}.op" for k, v in LOCK["operators"].items() if nodes.get(k, {}).get("op") != v]
    missing += [f"assets.{k}" for k, v in LOCK["assets"].items() if source["assets"].get(k) != v]
    _require(not missing, "dependencies", "缺少必要節點、材質或版本不符", missing=missing, expected=LOCK)
    _keys(source["assets"], "assets", LOCK["assets"])
    for key, links in _LINKS.items():
        path = f"nodes.{key}.inputs"
        inputs = nodes[key]["inputs"]
        optional = {"lots": ["capacity", "per_lot"], "homes": ["facade"]}.get(key, [])
        _keys(inputs, path, [*links, *optional])
        for port, link in links.items():
            _require(inputs[port] == link, f"{path}.{port}", "來源不符城市圖", expected=link)
    _require(source["outputs"] == _OUTPUTS, "outputs", "輸出埠不符城市圖", expected=_OUTPUTS)
    lots = nodes["lots"]["inputs"]
    for name in ("capacity", "per_lot"):
        path = f"nodes.lots.inputs.{name}"
        _keys(lots[name], path, "literal")
        value = lots[name]["literal"]
        _require(type(value) is int and value > 0, path)
    capacity, per_lot = lots["capacity"]["literal"], lots["per_lot"]["literal"]
    _require(capacity <= 10 * per_lot, "nodes.lots.inputs.capacity", "每區最多十個槽位")
    _require(source["parameters"]["population"]["value"] <= capacity * len(names),
             "parameters.population.value", "總容量不足")
    facade = _asset(nodes["homes"]["inputs"]["facade"], "nodes.homes.inputs.facade")
    _require(isinstance(source["overrides"], list), "overrides")
    overrides = {}
    for i, override in enumerate(source["overrides"]):
        path = f"overrides[{i}]"
        _keys(override, path, "target field base value")
        target = override["target"]
        _require(isinstance(target, str) and target and target not in overrides, path + ".target")
        _require(override["field"] == "facade", path + ".field")
        _asset(override["base"], path + ".base")
        _asset(override["value"], path + ".value")
        overrides[target] = override
    return capacity, per_lot, facade, overrides


def _digest(data):
    binary = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                        allow_nan=False).encode("utf-8")
    return hashlib.sha256(binary).hexdigest()


def _lots(world, tile, width, population, rank, capacity, per_lot):
    count = min(capacity, max(0, population - rank * capacity))
    x, y = tile["xy"]
    plots, distribution = [], []
    for i, offset in enumerate(range(0, count, per_lot)):
        key = f"{world}/{tile['id']}/lots/lot-{i+1:02d}"
        plots.append({"id": key, "tile": tile["id"], "index": i,
                      "center": [(x + (i % 5 + .5) / 5) * width, (y + (i // 5 + .5) / 2) * width],
                      "size": [width / 5, width / 2]})
        distribution.append({"id": key, "tile": tile["id"], "index": i,
                             "count": min(per_lot, count - offset)})
    return {"plots": plots, "distribution": distribution}


def _instance(plot, node):
    world, tile, _, lot = plot["id"].split("/")
    return {"id": f"{world}/{tile}/{node}/{lot}",
            "tile": plot["tile"], "index": plot["index"]}


def _people(distribution):
    for plot in distribution:
        agent = _instance(plot, "people")
        for ordinal in range(plot["count"]):
            yield {**agent, "id": f"{agent['id']}/{ordinal:03d}", "ordinal": ordinal}


def _traffic(roads, residents, seed):
    for agent in residents:
        world, tile, _, slot = agent["id"].split("/", 3)
        key = f"{world}/{tile}/traffic/{slot}"
        phase = int(_digest([seed, key, "phase"])[:12], 16) / 2**48
        yield {"id": key, "resident_id": agent["id"], "tile": agent["tile"],
               "street_id": roads[agent["index"]]["id"], "phase": phase}


def evaluate(source: dict, previous: dict | None = None) -> dict:
    """Evaluate the six locked operators without modifying the source or last good world."""
    capacity, per_lot, facade, overrides = _validate(source)
    world = source["id"]
    prev = previous if previous and previous.get("world_id") == world else {}
    params = source["parameters"]
    seed, width = source["seed"], source["space"]["tile_size"]
    model = {"world_id": world, "seed": seed, "tile_size": width, "lock": copy.deepcopy(LOCK),
             "timeline": copy.deepcopy(source["timeline"]), "tiles": [], "conflicts": [],
             "cache": {"evaluated": [], "reused": [], "unchanged": []}, "digests": {}}
    ports = ("plots", "distribution", "streets", "buildings", "residents", "motion")
    old = defaultdict(lambda: defaultdict(list))
    for port in ports:
        model[port] = []
        for item in prev.get(port, []):
            old[item["tile"]][port].append(item)
    previous_tiles = {tile["id"] for tile in prev.get("tiles", [])}
    current_tiles = set()
    changed = set()

    def run(tile_id, node, inputs, emit, produce):
        key = f"{tile_id}/{node}"
        signature = _digest([LOCK["operators"][node], world, inputs])
        prior = prev.get("digests", {}).get(key, {})
        if prior.get("inputs") == signature:
            model["cache"]["reused"].append(key)
            model["digests"][key] = copy.deepcopy(prior)
            return {port: copy.deepcopy(old[tile_id][port]) for port in emit}
        model["cache"]["evaluated"].append(key)
        outputs = produce()
        digests = {port: _digest(value) for port, value in outputs.items()}
        if digests == prior.get("outputs"):
            model["cache"]["unchanged"].append(key)
        else:
            changed.add(tile_id)
        model["digests"][key] = {"inputs": signature, "outputs": digests}
        return outputs

    for rank, tile in enumerate(sorted(source["space"]["tiles"], key=lambda t: t["xy"])):
        t = tile["id"]
        current_tiles.add(t)
        prefix = f"{world}/{t}/homes/"
        edits = {k: v for k, v in overrides.items() if k.startswith(prefix)}
        pop = params["population"]["value"]
        results = run(t, "lots", [tile, width, pop, rank, capacity, per_lot],
                      ["plots", "distribution"], lambda: _lots(world, tile, width, pop, rank, capacity, per_lot))
        plots, dist = results["plots"], results["distribution"]
        results.update(run(t, "roads", plots, ["streets"],
                           lambda: {"streets": [_instance(p, "roads") for p in plots]}))

        def homes():
            buildings = []
            for plot in plots:
                item = _instance(plot, "homes")
                edit = edits.get(item["id"])
                color = facade
                if edit and facade in (edit["base"]["asset"], edit["value"]["asset"]):
                    color = edit["value"]["asset"]
                buildings.append({**item, "facade": color})
            return {"buildings": buildings}

        results.update(run(t, "homes", [plots, LOCK["assets"], facade, edits], ["buildings"], homes))
        results.update(run(t, "people", dist, ["residents"], lambda: {"residents": list(_people(dist))}))
        streets, agents = results["streets"], results["residents"]
        results.update(run(t, "traffic", [streets, agents, seed, source["timeline"]], ["motion"],
                           lambda: {"motion": list(_traffic(streets, agents, seed))}))
        model["tiles"].append({**copy.deepcopy(tile), "residents": len(agents)})
        for port in ports:
            model[port].extend(results[port])

    old["_world"]["lighting"] = prev.get("lighting")
    elevation = params["sun_angle"]["value"]
    model.update(run("_world", "sun", elevation, ["lighting"],
                     lambda: {"lighting": [{"id": world + "/_world/sun/light", "elevation": elevation}]}))
    model["sun_angle"] = elevation
    model["summary"] = {key: len(model[key]) for key in _OUTPUTS}
    before = {b["id"]: b for b in prev.get("buildings", [])}
    after = {b["id"]: b for b in model["buildings"]}
    model["changes"] = {"added": sorted(after.keys() - before.keys()),
                        "removed": sorted(before.keys() - after.keys()),
                        "modified": sorted(k for k in after.keys() & before.keys() if after[k] != before[k])}
    model["affected"] = sorted(changed | (previous_tiles - current_tiles))
    for target, edit in overrides.items():
        if target not in after or facade not in (edit["base"]["asset"], edit["value"]["asset"]):
            model["conflicts"].append({**copy.deepcopy(edit),
                                       "reason": "missing_target" if target not in after else "changed_base",
                                       "generated": {"asset": facade} if target in after else None})
    return model
