"""P11 獨立球體求解器。採公尺、秒、Z 軸朝上，state 只含 JSON 資料。"""

import math
import re
from bisect import bisect_left

from . import B3DError


_VERSIONS = {"ballistic": "ballistic@1.0.0", "symplectic": "symplectic@1.0.0"}
TOLERANCE = 1e-10


def _reject(path, reason):
    raise B3DError("INVALID_ARGUMENT", f"{path} {reason}", {"path": path})


def _object(value, path, fields):
    if not isinstance(value, dict):
        _reject(path, "必須是物件")
    for key in value:
        if key not in fields:
            _reject(f"{path}.{key}", "不支援此欄位")


def _integer(value, path, lo, hi):
    if type(value) is not int or not lo <= value <= hi:
        _reject(path, f"必須是 {lo} 到 {hi} 的整數")
    return value


def _number(value, path):
    if type(value) not in (int, float) or not -1e30 <= value <= 1e30:
        _reject(path, "必須是有限數值，絕對值不可超過 1e30")
    return float(value)


def _vector(value, path):
    if not isinstance(value, list) or len(value) != 3:
        _reject(path, "必須是三維向量")
    return [_number(v, f"{path}[{i}]") for i, v in enumerate(value)]


def version(config):
    solver = config.get("solver", "ballistic")
    if not isinstance(solver, str) or solver not in _VERSIONS:
        _reject("solver", "必須是 ballistic 或 symplectic")
    return _VERSIONS[solver]


def normalize(config):
    """驗證並生成全新的規範資料，不修改呼叫者物件。"""
    _object(config, "config", {"fps", "start", "end", "solver", "checkpoint_every",
                               "seed", "floor", "gravity", "bodies"})
    version(config)
    start = _integer(config.get("start", 1), "start", 1, 1048574)
    end = _integer(config.get("end", 120), "end", start, 1048574)
    floor = _number(config.get("floor", 0), "floor")
    raw_bodies = config.get("bodies", [{}])
    if not isinstance(raw_bodies, list) or not raw_bodies:
        _reject("bodies", "至少要有一個球體")
    bodies = []
    names = set()
    for i, raw in enumerate(raw_bodies):
        path = f"bodies[{i}]"
        _object(raw, path, {"name", "radius", "position", "velocity", "restitution",
                            "color", "impulses", "damping", "floor"})
        name = raw.get("name", "Ball" if not i else f"Ball_{i + 1}")
        if (not isinstance(name, str) or not name.strip() or not name.isprintable()
                or len(name.encode("utf-8")) > 63 or name in names):
            _reject(path + ".name", "名稱必須非空、可列印、唯一，UTF-8 最多 63 位元組")
        names.add(name)
        color = raw.get("color", "#FF8800")
        if not isinstance(color, str) or not re.fullmatch(r"#[a-fA-F0-9]{6}", color):
            _reject(path + ".color", "必須是 #RRGGBB 色碼")
        radius = _number(raw.get("radius", 0.3), path + ".radius")
        restitution = _number(raw.get("restitution", 0.8), path + ".restitution")
        damping = _number(raw.get("damping", 0), path + ".damping")
        if radius <= 0:
            _reject(path + ".radius", "半徑必須大於零")
        if not 0 <= restitution <= 1:
            _reject(path + ".restitution", "恢復係數必須位於 0 至 1")
        if damping < 0:
            _reject(path + ".damping", "阻尼不可為負")
        ground = _number(raw.get("floor", floor), path + ".floor")
        pos = _vector(raw.get("position", [0, 0, 3]), path + ".position")
        if pos[2] < ground + radius - 1e-12:
            _reject(path + ".position", "球底不得低於地面")
        pos[2] = max(ground + radius, pos[2])
        velocity = _vector(raw.get("velocity", [1, 0, 0]), path + ".velocity")
        events = raw.get("impulses", [])
        if not isinstance(events, list):
            _reject(path + ".impulses", "必須是陣列")
        impulses = {}
        for j, event in enumerate(events):
            field = f"{path}.impulses[{j}]"
            _object(event, field, {"frame", "delta_v"})
            frame = _integer(event.get("frame"), field + ".frame", start, end)
            if frame in impulses:
                _reject(field + ".frame", "同一影格的速度增量請合為一筆")
            impulses[frame] = _vector(event.get("delta_v"), field + ".delta_v")
        bodies.append(dict(name=name, radius=radius, position=pos, velocity=velocity, floor=ground,
                           restitution=restitution, damping=damping, color=color.upper(),
                           impulses=[dict(frame=k, delta_v=impulses[k]) for k in sorted(impulses)]))
    return dict(start=start, end=end, solver=config.get("solver", "ballistic"), floor=floor,
                fps=_integer(config.get("fps", 24), "fps", 1, 32767),
                checkpoint_every=_integer(config.get("checkpoint_every", 24),
                                          "checkpoint_every", 1, 1048574),
                seed=_integer(config.get("seed", 42), "seed", -(2**63), 2**63 - 1),
                gravity=_vector(config.get("gravity", [0, 0, -9.81]), "gravity"), bodies=bodies)


def _impulse(body, velocity, frame):
    # 事件已依影格排序，重播不依賴上一次執行的游標。
    impulses = body["impulses"]
    i = bisect_left(impulses, frame, key=lambda e: e["frame"])
    if i < len(impulses) and impulses[i]["frame"] == frame:
        return [v + dv for v, dv in zip(velocity, impulses[i]["delta_v"])]
    return velocity.copy()


def initial(config, body):
    return {"position": body["position"].copy(),
            "velocity": _impulse(body, body["velocity"], config["start"])}


def _ballistic_z(h, v, g, dt, e):
    """精確定位下落接觸時刻，後續碰撞週期依恢復係數形成等比級數。"""
    free = (max(0.0, h + (v + 0.5 * g * dt) * dt), v + g * dt)
    discriminant = v * v - 2 * g * h
    if discriminant < 0 or (v >= 0 and g >= 0):
        return free
    speed = math.sqrt(discriminant)
    hit = 2 * h / (speed - v) if v < 0 else (v + speed) / -g
    if hit > dt:
        return free
    t = dt - hit
    rebound = e * speed
    if g < 0:
        period = 2 * rebound / -g
        if period == 0 or t * (1 - e) >= period:
            return 0.0, 0.0
        if period <= t:
            if e == 1:
                t %= period
            else:
                # 求出已經完成的整段飛行，極小跳躍也無須逐次迴圈。
                count = math.floor(math.log1p(-t * (1 - e) / period) / math.log(e))
                elapsed = period * (-math.expm1(count * math.log(e)) / (1 - e))
                rebound *= e ** count
                t = max(0.0, t - elapsed)
    return max(0.0, (rebound + 0.5 * g * t) * t), rebound + g * t


def step(config, body, state, frame):
    """從 frame−1 積分到 frame。先施加衝量，最後以指數衰減速度。"""
    dt = 1 / config["fps"]
    gravity = config["gravity"]
    floor = body["floor"] + body["radius"]
    e = body["restitution"]
    p = state["position"].copy()
    v = _impulse(body, state["velocity"], frame)
    if config["solver"] == "ballistic":
        for i in (0, 1):
            p[i] += (v[i] + gravity[i] * 0.5 * dt) * dt
            v[i] += gravity[i] * dt
        h, v[2] = _ballistic_z(max(0.0, p[2] - floor), v[2], gravity[2], dt, e)
        p[2] = floor + h
    else:
        # 半隱式 Euler，分成八步以減少碰撞時差。
        sub = dt / 8
        for _ in range(8):
            for i in range(3):
                v[i] += gravity[i] * sub
                p[i] += v[i] * sub
            if p[2] <= floor and v[2] < 0:
                if abs(v[2]) <= abs(gravity[2]) * sub:
                    p[2], v[2] = floor, 0.0
                else:
                    p[2] = floor + (floor - p[2]) * e
                    v[2] *= -e
    decay = math.exp(-body["damping"] * dt)
    return dict(position=p, velocity=[k * decay for k in v])
