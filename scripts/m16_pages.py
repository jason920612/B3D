"""實跑 M16 CPU 分頁、接縫及配額切換。G2 效能與 GPU 峰值另驗。"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import tempfile
import uuid


def make_scene(full=True):
    faces = []

    def quad(name, p, q, r, s, material):
        for xyz, uv in [([p, q, r], [[0, 0], [1, 0], [1, 1]]),
                        ([p, r, s], [[0, 0], [1, 1], [0, 1]])]:
            faces.append(dict(entity_id=name, primitive_id=len(faces), material=material,
                              a=xyz[0], b=xyz[1], c=xyz[2], uv=uv if "texture" in material else [[0, 0]]*3))

    def slope(x, y):
        return [x, y, y/8]

    if full == "lod":
        def tilted(x, y):
            return [x, y, .01 if x == 0 and y == 0 else 0.]

        for x in range(-3, 3):
            for y in range(-3, 3):
                quad("ground", tilted(x, y), tilted(x+1, y), tilted(x+1, y+1),
                     tilted(x, y+1), dict(base_color=[.2, .4, .6]))
    elif full:
        # 閉合斜坡。頂底共用同組邊界頂點，四周逐格封口。
        for x in range(-8, 8):
            for y in range(-4, 4):
                a, b, c, d = [slope(x+u, y+v) for u, v in ((0, 0), (1, 0), (1, 1), (0, 1))]
                mat = dict(base_color=[.6, .5, .4])
                quad("ramp", a, b, c, d, mat)
                e, f, g, h = [[i, j, -1] for i, j, _ in (a, b, c, d)]
                quad("ramp", h, g, f, e, mat)
                mat = dict(base_color=[.25, .3, .3])
                if x == -8:
                    quad("ramp", a, d, h, e, mat)
                if x == 7:
                    quad("ramp", c, b, f, g, mat)
                if y == -4:
                    quad("ramp", b, a, e, f, mat)
                if y == 3:
                    quad("ramp", d, c, g, h, mat)
        quad("fence", [-7, 0, 0], [7, 0, 0], [7, 0, 2], [-7, 0, 2],
             dict(texture=0, alpha_cutoff=.5, base_color=[1, 1, 1]))
    else:
        quad("floor", [-1, -1, 0], [1, -1, 0], [1, 1, 0], [-1, 1, 0], dict(base_color=[1, 1, 1]))
    n = 257 if full is True else 1
    rgba = []
    for y in range(n):
        for x in range(n):
            v = 255*((x//9 + y//9) % 2)
            rgba.extend([v, 255-v, v, 255*((x//11) % 2)])
    camera = dict(position=[0, -13, 7], target=[0, 0, 0], up=[0, 0, 1], fov_y_deg=55)
    return dict(camera=camera, triangles=faces, textures=[dict(size=n, rgba=rgba)], lights=[], missing_cells=[])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, default=Path(".runtime/game/build/b3d-game.exe"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    evidence = dict(platform=platform.platform(), build=hashlib.sha256(args.exe.read_bytes()).hexdigest())
    with tempfile.TemporaryDirectory() as tmp:
        def run(name, full, path, error=None):
            parameters = dict(scene=make_scene(full), width=320, height=180, audit=bool(full),
                              profile="advanced", budgets={}, camera_path=path)
            payload = dict(protocol="1.0", request_id=uuid.uuid4().hex,
                           operation="game.render.pages", parameters=parameters)
            data = json.dumps(payload, separators=(",", ":")).encode()
            proc = subprocess.run([str(args.exe.resolve()), "--root", tmp], input=data+b"\n", capture_output=True)
            if not proc.stdout:
                raise RuntimeError((proc.returncode, proc.stderr))
            reply = json.loads(proc.stdout)
            evidence[name] = reply
            if error:
                assert reply["error"]["code"] == error, reply
                return
            if not reply["success"]:
                raise RuntimeError(reply)
            return reply["result"]["frames"]

        frames = run("saturation", True, [
            dict(position=[x, -13, 7], budgets={"texture_bytes": 150000, "geometry_bytes": 20000})
            for x in (-5, 0, 5)])
        near, bad, stale, reset = run("near", True, [
            {}, {"budgets": {"inject_bad_page": True}}, {"budgets": {"inject_stale_page": True}},
            {"budgets": {"device_reset": True}}])
        assert all(x["requested_texture_bytes"] > 300000 >= 2*x["texture_bytes"]
                   and x["requested_geometry_bytes"] > 40000 >= 2*x["geometry_bytes"]
                   and x["level"] == 2 and x["mips"][0] > 0 for x in frames)
        assert near["max_error_px"] <= 1 and near["mips"] == [0] and near["level"] == 0
        assert sum(p["triangles"] for p in near["geometry_pages"]) < len(make_scene()["triangles"])
        assert bad["rejected_pages"] and stale["rejected_pages"]
        assert reset["generation"] > stale["generation"]
        for item in frames+[near, bad, stale, reset]:
            assert item["samples"] and item["covered_pixels"] and item["max_channel_delta"] <= 2/255
            assert not any(item[k] for k in ("holes", "duplicate_coverage", "stale_samples", "mask_errors"))
            assert all(p["generation"] == item["generation"] for p in item["texture_pages"] if p["valid"])
        far, close, back = run("lod", "lod", [
            dict(position=[0, -20000, 10000]), dict(position=[0, -13, 7]),
            dict(position=[0, -20000, 10000])])
        assert close["geometry_pages"][0]["leaf"] and close["max_error_px"] <= 1
        assert not far["geometry_pages"][0]["leaf"] and far["page_digest"] == back["page_digest"]
        assert far["page_digest"] != close["page_digest"]
        assert far["geometry_pages"][0]["triangles"] < close["geometry_pages"][0]["triangles"]
        pressure = run("pressure", False, [{"budgets": {"available_bytes": 0}}]+[{"budgets": {}}]*600)
        assert pressure[0]["transitions"] == [1, 2, 3, 4, 5]
        assert all(f["level"] == 5-i//120 for i, f in enumerate(pressure))
        run("strict", False, [{"budgets": {"strict": True, "geometry_bytes": 0}}], "RESOURCE_EXHAUSTED")
    if args.out:
        args.out.parent.mkdir(exist_ok=True, parents=True)
        args.out.write_text(json.dumps(evidence, separators=(",", ":")), encoding="utf-8")
    print(json.dumps(dict(M16_A01="cpu", M16_A06="policy_only", generation=reset["generation"],
                          pages=len(near["geometry_pages"]), coverage=near["covered_pixels"],
                          max_channel_delta=near["max_channel_delta"], saturation=frames[0]["requested_texture_bytes"]/150000,
                          near_error_px=near["max_error_px"], recovery_frames=len(pressure)-1)))


if __name__ == "__main__":
    main()
