"""M17-A05/A06. Independently audit the native volume3d trajectory via m17_accept."""
from copy import deepcopy
import gzip
import json
import math

DT = 1 / 60
DX = .25
RHO = 1000.
ZERO = [0., 0., 0.]
TANK = dict(type="liquid", model="volume3d", system_id="tank", sealed=True,
            level_m=1., source_m3=1.)


def norm(v):
    return math.hypot(*v)


def add(*vectors):
    return [math.fsum(x) for x in zip(*vectors, strict=True)]


def scale(a, vector):
    return [a * x for x in vector]


def sub(u, v):
    return add(u, scale(-1, v))


def cross(a, b):
    return [a[i-2] * b[i-1] - a[i-1] * b[i-2] for i in range(3)]


def close(a, b, desc, tol=1e-9):
    error = math.dist(a, b) if isinstance(a, (list, tuple)) else abs(a - b)
    if not error <= tol:
        raise AssertionError((desc, a, b, error, tol))
    return error


def action(kind, tick, **payload):
    return dict(system_id="tank", tick=tick, kind=kind, payload=payload)


def fluid_momentum(grid):
    # Translational motion at voxel centres plus angular momentum about each centre.
    momenta = [cell["momentum_kg_m_s"] for cell in grid]
    moments = []
    for cell, p in zip(grid, momenta, strict=True):
        centre = [(i + .5) * DX for i in cell["index"]]
        moments.append(add(cross(centre, p), cell["spin_kg_m2_s"]))
    return add(*momenta), add(*moments)


def rigid_momentum(body):
    mass = body["mass_kg"]
    p = scale(mass, body["velocity_m_s"])
    spin = scale(.4 * mass * body["radius_m"]**2, body["omega_rad_s"])
    close(norm(body["orientation_wxyz"]), 1., "body orientation")
    return p, add(cross(body["position_m"], p), spin)


def recover_exchange(old, new, tick, load):
    e = new["exchange"]
    p0, l0 = rigid_momentum(old["body"])
    p1, l1 = rigid_momentum(new["body"])
    q0, h0 = fluid_momentum(old["grid"])
    q1, h1 = fluid_momentum(new["grid"])
    gravity = [0., 0., -9.81 * old["body"]["mass_kg"]]
    expected = scale(DT, add(gravity, load.get("force_n", ZERO)))
    close(e["external_impulse_ns"], expected, (tick, "external force"))
    torque = cross(old["body"]["position_m"], gravity)
    if load:
        torque = add(torque, cross(load["point_m"], load["force_n"]))
    close(e["external_angular_nms"], scale(DT, torque), (tick, "external torque"))
    body_p = sub(sub(p1, p0), add(e["external_impulse_ns"], e["wall_impulse_ns"]))
    body_l = sub(sub(l1, l0), add(e["external_angular_nms"], e["wall_angular_nms"]))
    liquid_p = sub(sub(q1, q0), e["fluid_support_ns"])
    liquid_l = sub(sub(h1, h0), e["fluid_support_angular_nms"])
    impulse = new.get("interface_impulse_ns", ZERO)
    point = new.get("interface_point_m", ZERO)
    close(body_p, impulse, (tick, "interface force"))
    close(body_l, cross(point, impulse), (tick, "interface moment"))
    body = new["body"]
    for axis, value in enumerate(body["position_m"]):
        hi = len(new["cells"]) if axis == 0 else 1.
        assert body["radius_m"] - 1e-10 <= value <= hi - body["radius_m"] + 1e-10
    for key, value in (("body_impulse_ns", body_p), ("body_angular_nms", body_l),
                       ("fluid_impulse_ns", liquid_p), ("fluid_angular_nms", liquid_l)):
        close(e[key], value, (tick, key))
    residual_p = close(add(body_p, liquid_p), ZERO, (tick, "P"), 1e-6 + 1e-4 * norm(body_p))
    residual_l = close(add(body_l, liquid_l), ZERO, (tick, "L"), 1e-6 + 1e-4 * norm(body_l))
    return dict(impulse_residual_ns=residual_p, angular_residual_nms=residual_l,
                impulse_ns=norm(body_p), angular_nms=norm(body_l),
                horizontal_ns=norm(body_p[:2]), angular_velocity_rad_s=norm(new["body"]["omega_rad_s"]))


def pressure_difference(grid, nx, connected):
    # Reconstruct pressure plus geometric head from the native wet volumes,
    # then inspect each usable face. Empty cells cannot be donors.
    potentials = []
    for cell in grid:
        elevation = cell["index"][2] * DX + cell["wet_m3"] / DX**2
        potentials.append(cell["pressure_pa"] + 9.81 * RHO * elevation)
    largest = 0.
    for k, cell in enumerate(grid):
        x, y, z = cell["index"]
        for stride, valid in ((1, x + 1 < nx and (x != 3 or connected)),
                              (nx, y < 3), (nx * 4, z < 3)):
            if valid:
                delta = potentials[k] - potentials[k + stride]
                donor = cell if delta > 0. else grid[k + stride]
                if donor["volume_m3"] > 1e-14:
                    largest = max(largest, abs(delta))
    return largest


def inspect_grid(old, state, tick):
    grid = state["grid"]
    nx = 4 * len(state["cells"])
    assert len(grid) == nx * 16
    total = [0.] * (nx // 4)
    wet = [0.] * len(total)
    transfers = [0.] * len(total)
    net = source = largest = 0.
    for k, (before, cell) in enumerate(zip(old["grid"], grid, strict=True)):
        x, y, z = cell["index"]
        assert 0 <= x < nx and 0 <= y < 4 and 0 <= z < 4 and k == x + nx * (y + 4 * z)
        inflow = 0.
        for axis, (pos, stride, size) in enumerate(((x, 1, nx), (y, nx, 4), (z, nx * 4, 4))):
            face = cell["face_out_m3"][axis]
            if pos == size - 1 or (axis == 0 and x == 3 and not state["connected"]):
                close(face, 0., (tick, k, "closed face"), 1e-14)
            if pos > 0:
                inflow += grid[k-stride]["face_out_m3"][axis]
            inflow -= face
        close(cell["net_m3"], inflow, (tick, k, "face balance"), 1e-11)
        v = cell["volume_m3"]
        assert 0 <= v < math.inf
        wet[x // 4] += min(v, cell["capacity_m3"])
        if v > 0.:
            close(cell["rho_kg_m3"], RHO * v / min(v, cell["capacity_m3"]), (tick, k, "density"), 1e-7)
        residual = v - before["volume_m3"] - cell["net_m3"] - cell["source_m3"]
        close(residual, cell["residual_m3"], (tick, k, "residual"), 1e-11)
        largest = max(largest, abs(residual))
        total[x // 4] += v
        transfers[x // 4] += cell["net_m3"]
        net += cell["net_m3"]
        source += cell["source_m3"]
    close(pressure_difference(grid, nx, state["connected"]), state["pressure_residual_pa"],
          (tick, "pressure head difference"), 1e-7)
    close(net, 0., (tick, "interior flux"))
    close(largest, 0., (tick, "local volume"), 1e-11)
    close(sum(total) * RHO, state["mass_kg"], (tick, "grid mass"), 1e-7)
    for i, tank in enumerate(state["cells"]):
        close(wet[i], tank["level_m"], (tick, i, "measured level"))
        close(total[i], tank["volume_m3"], (tick, i, "tank volume"))
        close(transfers[i], tank["transfer_m3"], (tick, i, "partition flux"))
        assert -1e-10 <= total[i] <= tank["capacity_m3"] + 1e-10
    close(sum(total) - old["mass_kg"] / RHO, source, (tick, "mass source"))
    assert state["wall_crossings"] == 0 and state["wall_tests"] > 0
    return largest


def start(run, systems, events):
    run.call("configure", dict(systems=systems, tick=0, backend=run.backend))
    for i, event in enumerate(events):
        run.call("trigger", dict(source="test", sequence=i + 1,
                                 entity_id=event["system_id"], **event))
    return run.call("inspect", {})["state"]["systems"]["tank"]


def reject_corruptions(old, new, tick, load):
    # Change a copy only. Preserve global mass and the reported exchange totals.
    rejected = []
    for field in ("volume_m3", "momentum_kg_m_s", "spin_kg_m2_s"):
        changed = deepcopy(new)
        a, b = [c for c in changed["grid"] if c["volume_m3"] > .001][:2]
        if field == "volume_m3":
            a[field] += 1e-5
            b[field] -= 1e-5
        else:
            a[field][1] += 1e-3
        try:
            if field == "volume_m3":
                inspect_grid(old, changed, tick)
            else:
                recover_exchange(old, changed, tick, load)
        except AssertionError:
            rejected.append(field)
        else:
            raise AssertionError(("unnoticed corruption", field))
    return rejected


def run_case(run, name, config, count, events=(), gate=False, replay=None):
    systems = [TANK | config]
    if gate:
        systems.insert(0, dict(system_id="gate", type="fracture"))
    old = start(run, systems, events)
    loads = {event["tick"]: event["payload"] for event in events
             if event["system_id"] == "tank" and event["kind"] == "load"}
    maximum = {}
    summaries = []
    rejected = []
    trace = name + ".jsonl.gz"
    with gzip.open(run.output / trace, "wt", compresslevel=1, encoding="utf8") as out:
        for start_tick in range(0, count, 60):
            n = min(60, count - start_tick)
            rows = run.call("step", dict(steps=n, trace=True))["frames"]
            assert len(rows) == n
            for tick, frame in enumerate(rows, start_tick + 1):
                assert frame["tick"] == tick
                new = frame["systems"]["tank"]
                residual = inspect_grid(old, new, tick)
                values = dict(volume_residual_m3=residual,
                              pressure_residual_pa=abs(new["pressure_residual_pa"]))
                if config.get("coupling") == "two_way":
                    values.update(recover_exchange(old, new, tick, loads.get(tick, {})))
                    if tick in loads:
                        rejected = reject_corruptions(old, new, tick, loads[tick])
                for key, value in values.items():
                    assert math.isfinite(value), (tick, key, value)
                    maximum[key] = max(maximum.get(key, 0.), value)
                summaries.append(dict(tick=tick, digest=frame["digest"], events=frame["events"],
                                      components=new["components"], mass_kg=new["mass_kg"],
                                      levels_m=[c["level_m"] for c in new["cells"]],
                                      world_z_m=new["cells"][0]["world_z_m"]))
                out.write(json.dumps(frame, separators=(",", ":"), allow_nan=False) + "\n")
                old = new
    if replay is not None:
        run.call("restore", dict(tick=replay))
        for start_tick in range(replay, count, 60):
            n = min(60, count - start_tick)
            rows = run.call("step", dict(steps=n, trace=True))["frames"]
            for expected, actual in zip(summaries[start_tick:start_tick+n], rows, strict=True):
                for key in ("tick", "digest", "events"):
                    assert actual[key] == expected[key], (name, expected["tick"], key)
    result = dict(ticks=count, maximum=maximum, replay_from=replay, final=summaries[-1],
                  trace=trace, final_wall_tests=old["wall_tests"])
    if rejected:
        result["rejected_corruptions"] = rejected
    return result, summaries, old


def reject_pistons(run, two_tanks):
    piston = dict(area_m2=1., stroke_m=.001)
    if two_tanks:
        systems = [TANK | dict(second_level_m=1.)]
        events = [action("flow", 1, cell=0, pistons=[piston]),
                  action("flow", 1, cell=1, pistons=[piston | dict(stroke_m=-.001)])]
    else:
        systems = [TANK]
        events = [action("flow", 1, pistons=[piston, piston])]
    before = start(run, systems, events)
    revision = run.rev
    try:
        run.call("step", dict(steps=1))
    except RuntimeError as exc:
        issue = json.loads(str(exc))
        assert issue["code"] == "EXECUTION_FAILED", issue
        deficit = issue["details"]["deficit_m3"]
        close(deficit, .001 if two_tanks else .002, "displaced volume")
        after = run.call("inspect", {})
        assert after["revision"] == revision and after["state"]["tick"] == 0
        assert before == after["state"]["systems"]["tank"]
        return dict(deficit_m3=deficit, rolled_back=True, code=issue["code"])
    raise AssertionError("accepted incompatible piston volumes")


def check(run):
    a05 = {}
    for label, velocity in (("static", ZERO), ("translation", [2., -3., .5])):
        result, rows, last = run_case(run, label, dict(velocity_m_s=velocity), 600)
        drift = max(abs(row["mass_kg"] / RHO - 1.) for row in rows)
        error = max(abs(row["world_z_m"] - velocity[2] * row["tick"] * DT - 1.) for row in rows)
        assert drift <= .001 and error <= .01, (label, drift, error)
        close(last["momentum_kg_m_s"], scale(RHO, velocity), "world momentum", 1e-7)
        close(last["origin_m"], scale(10., velocity), "translated origin")
        p, l = fluid_momentum(last["grid"])
        close(p, ZERO, (label, "relative P"))
        close(l, ZERO, (label, "relative L"))
        layers = []
        for z in range(4):
            cells = [c for c in last["grid"] if c["index"][2] == z]
            densities = [c["rho_kg_m3"] for c in cells]
            assert len(cells) == 16 and min(densities) >= RHO - 1e-9
            close(min(densities), max(densities), "horizontal equilibrium", 1e-7)
            for cell in cells:
                close(cell["pressure_pa"], 35**2 * (cell["rho_kg_m3"] - RHO),
                      "pressure-density relation", 1e-6)
                close(cell["momentum_kg_m_s"], ZERO, "static momentum")
            layers.append(sum(densities) / 16)
        assert all(a > b for a, b in zip(layers, layers[1:])), layers
        # Interior pressure heads differ by exactly one voxel in static equilibrium.
        for lower, upper in zip(layers[:2], layers[1:3]):
            close((lower - upper) * 35**2 / (9.81 * RHO), DX, "hydrostatic gradient", 1e-6)
        result.update(max_relative_mass_drift=drift, max_level_error_m=error,
                      bottom_to_top_density_kg_m3=layers)
        a05[label] = result
    close(a05["static"]["bottom_to_top_density_kg_m3"],
          a05["translation"]["bottom_to_top_density_kg_m3"], "Galilean density")
    a05["piston"] = reject_pistons(run, False)
    a05["opposed_isolated_pistons"] = reject_pistons(run, True)
    inlet = action("flow", 1, rate_m3_s=.1, duration_ticks=60)
    result, rows, last = run_case(run, "supply", dict(level_m=.2), 60, [inlet])
    close(last["source_debit_m3"], .1, "source debit")
    close(last["source_m3"], .9, "remaining source")
    close(last["level_m"], .3, "inlet level", .01)
    for row in rows:
        close(row["mass_kg"], RHO * (.2 + .1 * row["tick"] * DT), "source mass", 1e-7)
    a05["supply"] = result
    a06 = {}
    config = dict(level_m=.2, second_level_m=.8, partition_system_id="gate")
    impact = dict(system_id="gate", tick=2, kind="load", payload=dict(work_j=10., point=[0., 0., 0.]))
    result, rows, last = run_case(run, "gate", config, 900, [impact], gate=True)
    assert rows[0]["components"] == [[0], [1]] and all(r["components"] == [[0, 1]] for r in rows[1:])
    assert [e["kind"] for row in rows for e in row["events"]] == ["fracture.break", "water.connected"]
    close(rows[0]["levels_m"], [.2, .8], "before breach", .01)
    assert last["opened_tick"] == 2 and 2 <= last["settled_tick"] <= 900
    first_equal = next(r["tick"] for r in rows if abs(r["levels_m"][0] - r["levels_m"][1]) < .001)
    assert first_equal == last["settled_tick"]
    assert last["pressure_residual_pa"] < result["maximum"]["pressure_residual_pa"]
    for row in rows:
        close(row["mass_kg"], RHO, ("partition mass", row["tick"]), 1e-7)
        if row["tick"] >= last["settled_tick"]:
            close(row["levels_m"], [.5, .5], "settled levels", .01)
    result.update(settle_s=(last["settled_tick"] - 1) * DT, events=rows[1]["events"],
                  before=rows[0], final_pressure_residual_pa=last["pressure_residual_pa"])
    a06["partition"] = result

    offset_load = action("load", 2, point_m=[1.5, .5, .75], force_n=[3., 6., -2.])
    config.update(coupling="two_way", body={})
    result, rows, last = run_case(run, "immersed", config, 60, [impact, offset_load], gate=True, replay=1)
    assert rows[0]["components"] == [[0], [1]] and rows[1]["components"] == [[0, 1]]
    assert [e["kind"] for e in rows[1]["events"]] == ["fracture.break", "water.connected"]
    for key in ("impulse_ns", "angular_nms", "horizontal_ns", "angular_velocity_rad_s"):
        assert result["maximum"][key] > 1e-6, key
    assert last["body"]["orientation_wxyz"] != [1., 0., 0., 0.]
    a06["exchange"] = result

    # An immersed sphere would traverse the positive X wall within one step.
    hit = dict(position_m=[.9, .5, .5], velocity_m_s=[2., .1, 0.])
    result, _, last = run_case(run, "wall", dict(coupling="two_way", body=hit), 1)
    close(last["body"]["position_m"][0], .91, "swept radius contact")
    close(last["body"]["velocity_m_s"][0], 0., "normal stop")
    assert last["exchange"]["wall_impulse_ns"][0] < 0.
    result["wall_impulse_ns"] = last["exchange"]["wall_impulse_ns"]
    a06["wall"] = result
    rising = dict(position_m=[.45, .5, .9])
    piston = action("flow", 1, pistons=[dict(area_m2=1., stroke_m=.02)])
    result, _, last = run_case(run, "roof", dict(coupling="two_way", body=rising, level_m=.2), 1, [piston])
    hit, = last["wall_hits"]
    roof_speed = -.02 / DT
    before_speed = -9.81 * DT
    assert hit["axis"] == 2
    close(hit["fraction"], .01 / ((before_speed - roof_speed) * DT), "moving roof impact time")
    close(last["body"]["position_m"][2], .89, "piston contact")
    close(last["body"]["velocity_m_s"][2], roof_speed, "piston speed")
    delta_k = .5 * last["body"]["mass_kg"] * (roof_speed**2 - before_speed**2)
    close(last["wall_work_j"] - last["wall_loss_j"], delta_k, "piston energy")
    result.update(hit=hit, work_j=last["wall_work_j"], loss_j=last["wall_loss_j"])
    a06["moving_roof"] = result
    return {"M17-A05-volume3d": a05, "M17-A06-volume3d": a06}
