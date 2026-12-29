"""M17-A08 從原生逐步輸出量測，另存同一快照的正投影圖。"""
import json
from math import cos, dist, pi, sin


def draw_snapshot(path, row):
    # 使用 SVG，驗收工具只需 Python 標準庫。所有座標來自同一 tick。
    systems = row["systems"]
    hair, flag, rain = (systems[k] for k in ("hair", "flag", "rain"))
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 500">',
           '<rect width="960" height="500" fill="#142e41"/>']

    def project(p):
        x, y, z = p
        return 205 + 480 * (x - .38*y), 270 - 480 * (z - 1.56 + .21*y)

    def points(seq):
        return " ".join("%.2f,%.2f" % project(p) for p in seq)

    def line(seq, color, width):
        svg.append(f'<polyline points="{points(seq)}" fill="none" '
                   f'stroke="{color}" stroke-width="{width}"/>')

    vertices, cols = flag["vertices"], flag["cols"]
    line([vertices[0], [*vertices[0][:2], 1.]], "#b6c8d2", 6)
    for j in range(flag["rows"] - 1):
        for i in range(cols - 1):
            k = i + cols*j
            patch = points(vertices[n] for n in (k, k+1, k+1+cols, k+cols))
            shade = int(143 + 60 * min(1., abs(vertices[k][1])))
            svg.append(f'<polygon points="{patch}" fill="rgb(240,{shade},63)" '
                       'stroke="#ffd29f" stroke-width=".65"/>')
    x, y = project(hair["head"])
    radius = 480 * hair["head_radius"]
    svg.append(f'<circle cx="{x}" cy="{y}" r="{radius}" fill="#648699"/>')
    for curve in hair["fine"]:
        line(curve, "#9f8067", 1)
    for curve in hair["curves"]:
        line(curve["x"], "#fbd7ae", 1.5)
    for drop in rain["live"]:
        tail = [p - v * .005 for p, v in zip(drop["x"], drop["v"])]
        line([drop["x"], tail], "#9adbee", 1.2)
    svg.append('<text x="32" y="468" fill="white" font-family="monospace" font-size="16">'
               f'M17-A08   /   tick {row["tick"]}   /   {hair["lod"]}   /   '
               f'wind {hair["wind"]} m/s   /   {len(rain["live"])} drops</text></svg>')
    path.write_text("\n".join(svg), encoding="utf8")


def check(run):
    hair = dict(system_id="hair", type="hair", guides=32, segments=4, length=.3,
                turns_deg=90, turn_ticks=30, far_ticks=[15, 35])
    rain = dict(system_id="rain", type="particles", rate=300, lifetime=.32, material="rain",
                position=[.56, 0, 2.1], extent=[1., .3, .01], direction=[0, 0, -4.5],
                seed=177, views=[[0, -2, 1.6], [0, -3, 1.6]], size=[.005, .005])
    flag = dict(system_id="flag", type="cloth", cols=7, rows=5, width=1., height=.5,
                origin=[.92, 0, 1.62], anchors=[0, 7, 14, 21, 28])
    wind = [2., 1., 0.]
    rows = run([flag, hair, rain], steps=45, wind=wind, budget={"particles": 100})
    reference = run([flag, hair | {"far_ticks": [0, 0]}], steps=45, wind=wind)
    disabled = run([flag], steps=45, wind=wind)
    assert len(rows) == len(reference) == len(disabled) == 45
    max_root = max_stretch = max_jump = 0
    trace = []
    for i, (row, baseline, bare) in enumerate(zip(rows, reference, disabled), 1):
        s = row["systems"]
        h = s["hair"]
        assert row["digest"] == bare["digest"] == baseline["digest"]
        assert h["wind"] == s["flag"]["wind"] == s["rain"]["wind"] == wind
        assert h["sample_tick"] == row["tick"] == s["rain"]["sample_tick"]
        assert len(h["curves"]) == 32 and len(h["fine"]) == (0 if 15 <= i < 35 else 32)
        assert s["rain"]["spawned"] == 5 and len(s["rain"]["live"]) <= 100
        yaw = pi / 2 * min(1, i / 30)
        assert abs(h["yaw_rad"] - yaw) < 1e-10
        samples = []
        for curve, control in zip(h["curves"], baseline["systems"]["hair"]["curves"]):
            x, y, z = curve["binding"]
            root = [x*cos(yaw) - y*sin(yaw), x*sin(yaw) + y*cos(yaw), z + 1.65]
            chain = curve["x"]
            max_root = max(max_root, dist(root, chain[0]))
            assert len(chain) == 5
            for a, b in zip(chain, chain[1:]):
                max_stretch = max(max_stretch, abs(dist(a, b) / .075 - 1))
            jump = dist(chain[-1], control["x"][-1])
            max_jump = max(max_jump, jump)
            assert curve["v"] == control["v"]
            samples.append({"root": chain[0], "tip": chain[-1], "lod_delta_m": jump})
        trace.append({"tick": i, "lod": h["lod"], "wind": h["wind"], "samples": samples,
                      "digest": row["digest"], "bare_digest": bare["digest"]})
        assert max_root <= .001 and max_stretch <= .05 and max_jump <= .005, i
    assert abs(rows[-1]["systems"]["flag"]["vertices"][-1][1]) > 1e-6
    (run.output / "a08.json").write_text(json.dumps(trace), encoding="utf8")
    draw_snapshot(run.output / "a08.svg", rows[-1])

    def emit(x, count):
        return dict(system_id="rain", tick=1, kind="emit", payload={"position": [x, 0, 2], "count": count})

    source = rain | {"rate": 0, "extent": [0, 0, 0]}
    test = run([source], [emit(80, 5), emit(0, 7)], budget={"particles": 6})[0]["systems"]["rain"]
    assert test["culled"] == {"far_secondary": 5, "rate_limit": 1, "budget_shrink": 0}
    assert len(test["live"]) == 6 and all(p["x"][0] == 0 for p in test["live"])
    assert test["live"] == run([source | {"views": [[0, -2, 1.6]]}],
                               [emit(0, 6)])[0]["systems"]["rain"]["live"]
    for bad in ([{"op": "emitter", "id": "a", "input": "b", "max_output": 10},
                 {"op": "transparent", "id": "b", "input": "a", "max_output": 10}],
                [{"op": "emitter", "id": "a"},
                 {"op": "transparent", "id": "b", "input": "a", "max_output": 10}]):
        try:
            run([source | {"graph": bad}])
        except RuntimeError as exc:
            assert "INVALID_ARGUMENT" in str(exc), str(exc)
        else:
            raise AssertionError("unbounded or cyclic graph accepted")
    return {"M17-A08": {"max_binding_error_m": max_root, "max_stretch": max_stretch,
                        "max_tip_delta_m": max_jump, "digest": rows[-1]["digest"],
                        "bare_digest": disabled[-1]["digest"], "frame": "a08.svg",
                        "trace": "a08.json", "culled": test["culled"]}}
