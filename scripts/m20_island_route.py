"""內嵌海島玩家的實際行駛、登塔軌跡及 D3D12 回放檢查。"""
from itertools import groupby
import json
from pathlib import Path

from m17_player import check, check_film, digest


def capabilities(caps, source):
    # Rebuild the reference with the frozen map compiler's --check option.
    reference = json.loads(source.read_bytes())
    island = caps["island"]
    check(island == dict(reference["metadata"], content_sha256=reference["sha256"]),
          "包內海島與重建內容不符")
    check(len(island["source_sha256"]) == 6 and reference["nodes"] == 77, "缺少來源或地標")
    check(island["road_collider"] == dict(center_m=[300, 32, -.5], size_m=[600, 6, 1]), "道路碰撞範圍")
    check(island["bindings"]["city"] == "city/west/homes/lot-01" and
          island["bindings"]["road"] == "road/span-0" and
          island["bindings"]["Beacon_Lamp"] == "Beacon_Lamp", "地標綁定")
    return reference["sha256"]


def journey(rows):
    observations = [row["observation"] for row in rows]
    legs = [list(group) for driving, group in groupby(observations, key=lambda ob: ob["driving"]) if driving]
    check(len(legs) == 2, "缺少來回駕駛")
    route = {}
    for name, sign, leg in zip(("outbound", "inbound"), (1, -1), legs):
        check(all(o["grounded"] and not o["blocked"] and o["position_m"][1:] == [32, 0] for o in leg),
              name + " 車輛離開路面或遇阻")
        xs = [o["position_m"][0] for o in leg]
        dx = [sign * (b - a) for a, b in zip(xs, xs[1:])]
        check(min(dx) >= 0 and max(dx) <= .31, name + " 異常位移")
        crossed = {int(x // 10) for x in xs}
        check(crossed == set(range(60)), name + " 路段缺失")
        points = {}
        for line in (256, 300, 512):
            points[str(line)] = next(o["tick"] for o in leg if sign * (o["position_m"][0] - line) >= 0)
        route[name] = dict(first=leg[0]["tick"], last=leg[-1]["tick"], spans=len(crossed),
                           max_step_m=max(dx), crossing_ticks=points)
    start, stop = legs[0][-1]["tick"], legs[1][0]["tick"] - 1
    tower = observations[start:stop]
    check(all(not o["driving"] and o["grounded"] and not o["blocked"] for o in tower),
          "塔前遇阻或失去支撐")
    ascent = [next(o["tick"] for o in tower if abs(o["position_m"][2] - z) < 1e-6)
              for z in (.2, .4, .6)]
    door = next(o["tick"] for o in tower if o["tower_open"])
    lit = next(o["tick"] for o in tower if o["beacon"])
    check(ascent[0] < ascent[1] < ascent[2] < lit and door < lit and
          all(o["beacon"] and o["rewards"] == 1 for o in observations[lit - 1:]), "塔內任務順序")
    route.update(stair_ticks=ascent, door_tick=door, lit_tick=lit)
    return route


def samples(folder: Path, renderer, through):
    film = check_film(folder, renderer, through, False)
    frames = {int(p.stem): p for p in folder.glob("*.bmp")}
    check(film["last_tick"] >= 3400, "缺少點亮後回程畫面")
    selected = {}
    for label, target in (("gate", 270), ("city", 1560), ("tower", 2600),
                          ("stairs", 2880), ("return", 3400)):
        tick = min(frames, key=lambda t: (abs(t - target), t))
        check(abs(tick - target) <= 60, "缺少畫面 " + label)
        selected[label] = dict(tick=tick, sha256=digest(frames[tick]))
    check(len({item["sha256"] for item in selected.values()}) == len(selected), "抽查畫面重複")
    return dict(first=film["first_tick"], last=film["last_tick"], count=film["count"],
                bytes=film["bytes"], selected=selected)
