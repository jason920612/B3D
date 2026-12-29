"""M16-A02/A03. Run the native CPU optics backend in an isolated workspace."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import subprocess
import tempfile
import uuid


def quad(x, name, first, reverse=False, **material):
    # Centre ray is on the shared diagonal. The front side faces -X.
    pts = [[x, -1, -1], [x, -1, 1], [x, 1, 1], [x, 1, -1]]
    out = []
    for i, corners in enumerate(((0, 1, 2), (0, 2, 3))):
        a, b, c = [pts[n] for n in (reversed(corners) if reverse else corners)]
        out.append(dict(a=a, b=b, c=c, entity_id=name, geometry_instance_id=name,
                        primitive_id=first+i, material=material))
    return out


def require(ok, info):
    if not ok:
        raise AssertionError(info)


def run(exe, root, report):
    def invoke(scene, rays=(), interfaces=()):
        params = dict(scene=scene, rays=list(rays), interfaces=list(interfaces))
        req = dict(protocol="1.0", request_id=str(uuid.uuid4()),
                   operation="game.render.trace", parameters=params)
        p = subprocess.run([str(exe), "--root", str(root)], input=json.dumps(req)+"\n",
                           capture_output=True, encoding="utf-8", timeout=120)
        require(p.returncode == 0, (p.stdout, p.stderr))
        answer = json.loads(p.stdout)
        require(answer.get("success"), answer)
        result = answer["result"]
        report["queries"].append(dict(request=json.loads(json.dumps(req)), result=result))
        require(result["backend"] == "cpu_bvh_f64", result)
        return result

    replay_a02(invoke)
    report["M16-A02"] = {"software": "pass", "hardware": "not_tested"}
    replay_a03(invoke, exe, root, report)


def replay_a02(invoke):
    """CPU 與 DXR 各自從相同輸入重播同一組解析案例。"""
    for shift in [0, 2**20]:
        rays = [dict(ray_id=str(i), origin=[shift, y, 0], direction=[1, 0, 0],
                     t_max_m=2, open=True) for i, y in enumerate([0, .25, -.25])]
        for gap in [.001, .0001, .00001]:
            near, far = 2-gap-.001, 2-gap
            triangles = quad(shift+near, "wall", 0)+quad(shift+far, "wall", 2, True)
            tested = invoke(dict(triangles=triangles), rays)["rays"]
            for i, trace in enumerate(tested):
                require(trace["status"] == "ok" and trace["blocked"], trace)
                expected = [near, near, far, far] if not i else [near, far]
                events = trace["events"]
                require(len(events) == len(expected), trace)
                for event, t in zip(events, expected):
                    lo, hi = event["t_interval_m"]
                    require(lo <= t <= hi and hi-lo < 1e-6, event)

        # UV=(0,0) with one fully transparent texel. A rejected texel must
        # remain diagnosable while the visibility search proceeds.
        scene = dict(textures=[dict(size=1, rgba=[255, 255, 255, 0])],
                     triangles=quad(shift+1, "fence", 0, texture=0))
        hole = invoke(scene, rays)["rays"]
        for ray in hole:
            require(ray["blocked"] is False and ray["events"]
                    and all(not e["covered"] for e in ray["events"]), ray)
        scene["triangles"] += quad(shift+1.5, "wall", 2)
        behind = invoke(scene, rays)["rays"]
        require(all(ray["blocked"] for ray in behind), behind)

        glass = quad(shift+1, "pane", 0, transmission=1)
        back = quad(shift+1.001, "pane", 2, True, transmission=1)
        pane = invoke(dict(triangles=glass+back), rays)["rays"][0]
        require(pane["status"] == "ok" and len(pane["events"]) == 4
                and sum(e["crossing"] for e in pane["events"]) == 2
                and not pane["events"][-1]["medium_stack"], pane)
        for invalid in (back, glass+quad(shift+1, "other", 4, transmission=1)):
            bad = invoke(dict(triangles=invalid), rays)["rays"][0]
            require(bad["status"] == "unresolved" and bad["blocked"] is None, bad)
        incomplete = invoke(dict(triangles=[], missing_cells=["unloaded"]), rays)["rays"][0]
        require(incomplete["status"] == "incomplete" and incomplete["blocked"] is None, incomplete)
        unknown = invoke(dict(triangles=[]), [dict(rays[0], medium_known=False)])["rays"][0]
        require(unknown["status"] == "unresolved", unknown)


def replay_a03(invoke, exe, root, report):
    settings = [(1, 1.5, 0), (1.5, 1, 0), (1.5, 1, 40), (1.5, 1, 43)]
    results = invoke(dict(triangles=[]), interfaces=[
        dict(n0=a, n1=b, angle_deg=c) for a, b, c in settings])["interfaces"]
    for interface, radiance in zip(results, [.426667, 2.16]):
        for k, v in dict(R=.04, T=.96, radiance=radiance, importance=.96).items():
            require(abs(interface[k]-v) <= .0001, interface)
        branch = interface["branches"]["transmit"]
        require(abs(branch["probability"]*branch["radiance_weight"]-radiance) < .0001, branch)
        slab = interface["slab"]
        require(abs(slab["R"]-1/13) < .001 and abs(slab["T"]-12/13) < .001, slab)
    deg = math.degrees(math.asin(1.5*math.sin(math.radians(40))))
    require(abs(results[2]["transmission_deg"]-deg) < .01, results[2])
    for result, (_, _, angle) in zip(results, settings):
        require(abs(result["reflection_deg"]-angle) < .01, result)
        require(result["reflected"][2] > 0, result)
        require(result["transmitted"] is None or result["transmitted"][2] < 0, result)
    require(results[3]["total_internal_reflection"] and results[3]["R"] == 1
            and results[3]["transmission_deg"] is None, results[3])
    report["M16-A03"] = "pass"

    def image(triangles, spp, expected, tolerance, name):
        camera = dict(position=[0, 0, 0], target=[1, 0, 0], up=[0, 0, 1])
        params = dict(scene=dict(camera=camera, triangles=triangles), width=1, height=1,
                      spp=spp, seed=23, jitter_px=[0, 0], max_depth=16)
        req = dict(protocol="1.0", request_id=str(uuid.uuid4()),
                   operation="game.render.reference", parameters=params)
        p = subprocess.run([str(exe), "--root", str(root)], input=json.dumps(req)+"\n",
                           capture_output=True, encoding="utf-8", timeout=180)
        require(p.returncode == 0, (p.stdout, p.stderr))
        artifact = json.loads(p.stdout)["result"]["items"][0]["frames"][0]["artifact"]
        frame = json.loads(Path(artifact).read_text(encoding="utf-8"))
        report[name] = dict(request=req, expected=expected, tolerance=tolerance, frame=frame)
        require(frame["status"] == "ok", frame)
        for c, measured in enumerate(frame["rgb"][0]):
            require(abs(measured-expected) < tolerance, frame)
            require(abs(measured-frame["direct"][0][c]-frame["indirect"][0][c]) < 1e-9, frame)

    # A square of half-width 1 at distance 2 subtends this projected solid angle.
    projected = 4/math.sqrt(5)*math.atan(1/math.sqrt(5))
    image(quad(1, "wall", 0, base_color=[.5]*3)+
          quad(-1, "light", 2, True, emission=[1]*3, base_color=[0]*3),
          32768, .5*projected/math.pi, .002, "mis_square")
    # A black-backed emitter receives only rays exiting the far side of a slab.
    image(quad(1, "pane", 0, transmission=1)+quad(1.1, "pane", 2, True, transmission=1)+
          quad(2, "light", 4, emission=[1]*3, base_color=[0]*3),
          65536, 12/13, .006, "slab_monte_carlo")
    absorption = dict(transmission=1, ior=1, sigma_a=[math.log(2)/.1]*3)
    image(quad(1, "pane", 0, **absorption)+quad(1.1, "pane", 2, True, **absorption)+
          quad(2, "light", 4, emission=[1]*3, base_color=[0]*3),
          1, .5, 1e-12, "beer_lambert")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, default=Path(".runtime/game/build/b3d-game.exe"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    out = args.out or Path(".runtime/m16")/("trace-"+uuid.uuid4().hex+".json")
    out.parent.mkdir(exist_ok=True, parents=True)
    report = dict(platform=platform.platform(), exe_sha256=hashlib.sha256(args.exe.read_bytes()).hexdigest(),
                  queries=[])
    try:
        with tempfile.TemporaryDirectory(prefix="m16-rays-") as root:
            run(args.exe.resolve(), root, report)
    finally:
        with out.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
        print(out)
    print(report["M16-A02"], report["M16-A03"])


if __name__ == "__main__":
    main()
