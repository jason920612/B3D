"""M17-A06 雙柱浮體的獨立收支重算。透過 m17_accept.py --only coupling 執行。"""
import json
import math

G, DT = 9.81, 1 / 60
BASE = dict(type="liquid", system_id="tank", coupling="two_way", buoy=True,
            area_m2=1., buoy_area_m2=.5, level_m=.575, buoy_z_m=.425, height_m=1.,
            buoy_height_m=.3, buoy_mass_kg=50., buoy_v_m_s=0., column_spacing_m=1.,
            bend_damping_ns_m=0., origin_m=[0., 0., 0.], density_kg_m3=1000.)


def close(actual, expected, label, tolerance=1e-8):
    if not math.isfinite(actual) or abs(actual - expected) > tolerance:
        raise AssertionError((label, actual, expected, tolerance))


def verify(config, frames, loads):
    """Recover interface reactions from separate column momentum changes about the world origin."""
    a, rho, m = (config[k] for k in ("buoy_area_m2", "density_kg_m3", "buoy_mass_kg"))
    z, h, v = (config[k] for k in ("buoy_z_m", "level_m", "buoy_v_m_s"))
    x, y, _ = config["origin_m"]
    half = config["column_spacing_m"] / 2
    positions = x - half, x + half
    mass = rho * a * (z + h)
    drag = config["bend_damping_ns_m"]
    loss = work = 0.
    maxima = {}

    def energy(left, right, speed):
        return (.5 * (m + mass) * speed**2 + m * G * left +
                .5 * G * rho * a * (left**2 + right**2))

    initial = energy(z, h, v)
    for tick, frame in enumerate(frames, 1):
        assert frame["tick"] == tick
        state = frame["systems"]["tank"]
        e = state["exchange"]
        z1, h1, v1 = (state[k] for k in ("buoy_z_m", "level_m", "buoy_v_m_s"))
        assert 0 < z1 < h1 < config["height_m"] and h1 - z1 < config["buoy_height_m"]
        vm, zm, hm = (v + v1) / 2, (z + z1) / 2, (h + h1) / 2
        accel = (v1 - v) / DT
        close(z1 - z, DT * vm, (tick, "kinematic"))
        close(state["mass_kg"], mass, (tick, "mass"))
        close(state["displaced_m3"], a * (h1 - z1), (tick, "displaced volume"))
        liquid_p = rho * a * (z1 - h1) * v1
        liquid_l = y * liquid_p, rho * a * (positions[1] * h1 - positions[0] * z1) * v1, 0.
        close(math.dist(state["momentum_kg_m_s"], (0., 0., liquid_p)), 0., (tick, "water P"))
        close(math.dist(state["angular_momentum_kg_m2_s"], liquid_l), 0., (tick, "water L"))
        load = loads.get(tick, 0.)
        close(e["applied_force_n"], load, (tick, "load"))
        # Bottom pressure from the free column. Momentum turning at the bend adds
        # a separate rho*A*v² for each end, including during flow reversal.
        free_force = rho * a * hm * (G - accel)
        pressure = free_force - drag * vm, free_force
        assert min(pressure) >= 0 and len(state["cells"]) == len(e["wall_forces_n"]) == 2
        water = []
        for i, (old, new, mid, sign) in enumerate(((z, z1, zm, 1), (h, h1, hm, -1))):
            cell = state["cells"][i]
            close(cell["surface_speed_m_s"], sign * v1, (tick, i, "surface velocity"))
            close(e["foot_pressure_pa"][i], pressure[i] / a, (tick, i, "foot pressure"))
            close(cell["level_m"], new, (tick, i, "level"))
            close(cell["volume_m3"], a * new, (tick, i, "volume"))
            close(cell["transfer_m3"], a * (new - old), (tick, i, "transfer"))
            wall = pressure[i] + rho * a * vm**2
            close(e["wall_forces_n"][i], wall, (tick, i, "wall"))
            delta_p = sign * rho * a * (new * v1 - old * v)
            water.append(delta_p - DT * (wall - rho * a * G * mid))
        close(water[1], 0., (tick, "free column impulse"))
        body = m * (v1 - v) - DT * (load - m * G)
        fluid = sum(water)
        close(e["interface_force_n"], body / DT, (tick, "force"))
        close(e["body_impulse_ns"], body, (tick, "body impulse"))
        close(e["liquid_impulse_ns"], fluid, (tick, "water impulse"))
        body_l = y * body, -positions[0] * body, 0.
        fluid_l = y * fluid, -sum(u * j for u, j in zip(positions, water)), 0.
        for key, expected in (("body", body_l), ("liquid", fluid_l)):
            close(math.dist(e[key + "_angular_impulse_nms"], expected), 0., (tick, key, "torque"))
        rp = abs(body + fluid)
        rl = math.hypot(*(p + q for p, q in zip(body_l, fluid_l)))
        assert rp <= 1e-6 + 1e-4 * abs(body) and rl <= 1e-6 + 1e-4 * math.hypot(*body_l)
        close(e["momentum_residual_ns"], 0., (tick, "reported impulse residual"))
        close(e["angular_residual_nms"], 0., (tick, "reported torque residual"))
        step_loss = drag * vm**2 * DT
        step_work = load * (z1 - z)
        body_energy_change = .5 * m * (v1**2 - v**2) + m * G * (z1 - z)
        close(e["interface_work_j"], body_energy_change - step_work, (tick, "interface work"))
        close(e["dissipated_j"], step_loss, (tick, "bend loss"))
        close(e["external_work_j"], step_work, (tick, "load work"))
        loss += step_loss
        work += step_work
        close(state["drag_loss_j"], loss, (tick, "damping"))
        close(state["external_work_j"], work, (tick, "external work"))
        drift = energy(z1, h1, v1) - initial + loss - work
        close(drift, 0., (tick, "energy drift"))
        close(e["energy_residual_j"], 0., (tick, "reported energy residual"))
        for key, value in (("energy_drift_j", abs(drift)), ("momentum_residual_ns", rp),
                           ("angular_residual_nms", rl), ("angular_exchange_nms", math.hypot(*body_l)),
                           ("volume_error_m3", abs(a * (z1 + h1) - mass / rho)),
                           ("speed_m_s", abs(v1))):
            maxima[key] = max(maxima.get(key, 0.), value)
        z, h, v = z1, h1, v1
    return dict(ticks=len(frames), maxima=maxima, final_z_m=z, final_level_m=h,
                external_work_j=work, drag_loss_j=loss, final_digest=frames[-1]["digest"])


def check(run):
    report = {}

    def experiment(name, config, count, loads=None, replay=None):
        loads = loads or {}
        actions = [dict(system_id="tank", kind="load", tick=t, payload=dict(force_z_n=f))
                   for t, f in loads.items()]
        frames = run([config], actions, steps=count, replay=replay)
        result = verify(config, frames, loads)
        result["trace"] = f"frames_{run.number:03}.json.gz"
        report[name] = result
        return frames

    rest = BASE | dict(buoy_z_m=.45, level_m=.55)
    experiment("rest", rest, 60)
    close(report["rest"]["maxima"]["speed_m_s"], 0., "rest")
    free = experiment("free", BASE, 600, replay=300)
    first = free[0]["systems"]["tank"]
    close(first["buoy_v_m_s"], .007422624249509127, "first velocity", 1e-12)
    close(first["exchange"]["interface_force_n"], 512.7678727485272, "first force")
    close(first["exchange"]["body_angular_impulse_nms"][1], 4.273065606237727, "first torque")
    omega = math.sqrt(2 * 1000 * G * .5 / 550)
    phase = 2 * math.atan(omega * DT / 2)
    errors = [abs(row["systems"]["tank"]["buoy_z_m"] -
                  (.45 - .025 * math.cos(row["tick"] * phase))) for row in free]
    close(max(errors), 0., "discrete free oscillation", 1e-10)
    report["free"]["max_oscillator_error_m"] = max(errors)

    shifted = BASE | dict(origin_m=[1.5, -2., .2], column_spacing_m=.8)
    other = experiment("shifted", shifted, 40)
    for first_run, moved in zip(free, other):
        close(first_run["systems"]["tank"]["buoy_z_m"], moved["systems"]["tank"]["buoy_z_m"],
              "translation invariance")
    assert report["shifted"]["maxima"]["angular_exchange_nms"] > 10
    damped = shifted | dict(bend_damping_ns_m=450., buoy_v_m_s=.04, area_m2=.8,
                            buoy_area_m2=.4, density_kg_m3=900., buoy_mass_kg=36.)
    experiment("driven", damped, 600, {3: 180., 20: -90.}, replay=10)
    assert report["driven"]["drag_loss_j"] > 0 and abs(report["driven"]["external_work_j"]) > .01
    close(report["driven"]["final_z_m"], .45, "settled", .001)

    def reject(op, params, code):
        before = run.call("inspect", {})
        try:
            run.call(op, params)
        except RuntimeError as error:
            issue = json.loads(str(error))
            assert issue["code"] == code, issue
        else:
            raise AssertionError(("expected rejection", op, code))
        after = run.call("inspect", {})
        assert before["revision"] == after["revision"] and before["state"] == after["state"]
        return issue

    unsupported = BASE | dict(sealed=True)
    report["sealed"] = reject("configure", dict(systems=[unsupported], tick=0, backend=run.backend),
                              "CAPABILITY_UNAVAILABLE")
    # A positive initial speed eventually brings the base above the free surface.
    run.call("configure", dict(systems=[rest | dict(buoy_v_m_s=.5)], tick=0, backend=run.backend))
    report["exit"] = reject("step", dict(steps=20), "EXECUTION_FAILED")
    assert report["exit"]["details"]["tick"] > 1
    return {"M17-A06-coupling": report}


def check_cli(exe, workspace):
    """Exercise the public parser on two instances, applying a load to only one."""
    from m17_cli import game, invoke, store

    game.BINARY = game._HOSTS["game"] = exe.resolve()
    store.init(workspace, "雙柱測試")
    calls = []

    def call(*args):
        code, reply = invoke("game", *args, "--workspace", str(workspace))
        assert code == 0, reply
        calls.append({"args": args, "reply": reply})
        return reply["result"]["items"]

    targets = [row["instance_id"] for row in call("runtime", "create", "left", "right", "--fixture", "counter")]
    assert len(set(targets)) == 2
    call("effects", "configure", *targets, "--tick", "0", "--systems", json.dumps([BASE]))
    load = ("effects", "trigger", targets[0], "--tick", "1", "--entity-id", "tank", "--system-id", "tank",
            "--kind", "load", "--source", "test", "--sequence", "1", "--payload", '{"force_z_n":80}')
    call(*load)
    assert call(*load)[0]["duplicate"]
    result = call("effects", "step", *targets, "--steps", "1")
    assert result[0]["digest"] != result[1]["digest"]
    states = [row["state"]["systems"]["tank"] for row in
              call("effects", "inspect", *targets, "--system-id", "tank",
                   "--fields", '["exchange","level_m","buoy_z_m"]')]
    assert [row["exchange"]["applied_force_n"] for row in states] == [80, 0]
    assert states[0]["buoy_z_m"] > states[1]["buoy_z_m"]
    assert states[0]["level_m"] < states[1]["level_m"]
    call("effects", "restore", *targets, "--tick", "0")
    replay = call("effects", "step", *targets, "--steps", "1")
    assert [row["digest"] for row in result] == [row["digest"] for row in replay]
    (workspace/"coupling-cli.json").write_text(json.dumps(calls, indent=2), encoding="utf8")
    print(workspace, len(calls), "CLI operations passed")


if __name__ == "__main__":
    import argparse
    from pathlib import Path
    from uuid import uuid4
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    args = parser.parse_args()
    assert __debug__, "Run without -O"
    check_cli(args.exe, Path(__file__).resolve().parents[1]/".runtime/m17"/("coupling-cli-"+uuid4().hex))
