"""以真實玩家 BMP 驗證 D3D12 日光遮蔽、同網格實例、降級與權威重播。"""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import subprocess
import sys


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def write(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf8")


# 初始視線沿 +X，螢幕向右為 -Y。灰板位於眼前右下方，遮光片高於眼睛，
# 因此感測區不會拍到遮光片本身。兩者共用同一網格及相同的圖元索引。
X0, Y0, ZEYE = -14.0, 32.0, 1.55
FLOOR, TOP = 1.32, 1.66
DX, DY = (TOP - FLOOR) * .52 / .47, (TOP - FLOOR) * -.41 / .47
BLOCK_X = 1.16
CENTERS = {"left": -.75, "right": -.94}


def content(center):
    def panel(x, y, z, width, depth):
        return dict(mesh="m16_panel", materials=["m16_gray"], visible=True, parent=None,
                    matrix=[width, 0, 0, X0 + x, 0, depth, 0, Y0 + y, 0, 0, 1, z, 0, 0, 0, 1])

    nodes = {"m16_receiver": panel(.80, -.55, FLOOR, .40, .70)}
    if center is not None:
        nodes["m16_occluder"] = panel(BLOCK_X, center, TOP, .14, .125)
    return dict(nodes=nodes, textures={}, materials={"m16_gray": {"base_color": [.36, .36, .36, 1]}},
                meshes={"m16_panel": dict(positions=[[-.5, -.5, 0], [.5, -.5, 0],
                                                     [.5, .5, 0], [-.5, .5, 0]],
                                          indices=[0, 1, 2, 0, 2, 3])})


def verify_pixels(images):
    focal = 270 / math.tan(1.17 / 2)
    sun_cosine = .47 / math.hypot(.52, -.41, .47)
    direct = 255 * .36 ** (1 / 2.2) * .4 * sun_cosine
    # 以像素中心反投影到水平面，再與遮光片求交。只排除 1 mm 邊界帶。
    counts = {name: dict(shadow=0, lit=0, wrong_shadow=0, wrong_lit=0)
              for name in ("left", "right", "removed")}
    for v in range(270, 540):
        x = (ZEYE - FLOOR) * focal / (v + .5 - 270)
        if not .68 < x < .93:
            continue
        expected_delta = direct * (1 - .88 * .0038 * x / (1 + .0038 * x))
        for u in range(480, 960):
            y = -(u + .5 - 480) * x / focal
            if not -.72 < y < -.34:
                continue
            index = 54 + (v * 960 + u) * 4
            reference = images["off"][index:index + 3]
            check(min(reference) > 120, f"receiver unavailable at {u},{v}")
            for name, c in counts.items():
                d = (max(abs(x + DX - BLOCK_X) - .07, abs(y + DY - CENTERS[name]) - .0625)
                     if name in CENTERS else 1)
                if abs(d) <= .001:
                    continue
                delta = [a-b for a, b in zip(reference, images[name][index:index + 3])]
                if d < 0:
                    c["shadow"] += 1
                    # 環境光與霧保留，僅扣日光。兩次 UNORM 量化另容許一級誤差。
                    c["wrong_shadow"] += int(any(abs(a - expected_delta) > 2 for a in delta))
                else:
                    c["lit"] += 1
                    c["wrong_lit"] += int(max(map(abs, delta)) > 1)
    return counts


def package_identity(exe, index_path, pin, product="player"):
    """核對本機預覽的 ZIP 和即將啟動的解壓目錄。"""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    try:
        from b3d.m20_archive import verify
    finally:
        sys.path.pop(0)
    raw = index_path.read_bytes()
    check(sha256(raw).hexdigest() == pin.lower(), "index digest")
    index = json.loads(raw)
    entry = {"player": "b3d-player.exe", "editor": ".runtime/game/build/b3d-game.exe"}[product]
    base = exe.parents[len(Path(entry).parts) - 1]
    check(index["external_distribution"] is False and exe == base / entry, "local "+product)
    row, = [r for r in index["packages"] if r["platform"] == "windows-x64" and r["product"] == product]
    check(row["filename"] == f"b3d-{product}-windows-x64.zip", "archive filename")
    manifest = verify(index_path.parent / row["filename"], row)
    expected = {f["path"]: f["sha256"] for f in manifest["files"]}
    expected["manifest.json"] = row["manifest_digest"]
    check(entry in expected, "missing entrypoint")
    found = {f.relative_to(base).as_posix() for f in base.rglob("*") if f.is_file()}
    check(found == expected.keys(), "unexpected "+product+" inventory")
    for name, digest in expected.items():
        path = base / name
        check(path.resolve() == path and sha256(path.read_bytes()).hexdigest() == digest, name)
    return dict(release_id=index["release_id"], index_sha256=pin.lower(), platform=row["platform"],
                artifact_id=row["artifact_id"], manifest_digest=row["manifest_digest"],
                product=product, build_id=row["build_id"], verified_files=len(expected))


def run(exe, out, index_path=None, pin=None):
    identity = package_identity(exe, index_path, pin) if index_path else {}
    check(not identity or not out.is_relative_to(exe.parent), "keep evidence outside the player package")
    out.mkdir(parents=True)
    report = dict(executable=str(exe), sha256=sha256(exe.read_bytes()).hexdigest(), runs={}, passed=False, **identity)

    def save():
        write(out / "report.json", report)

    def play(name, *args, error=None):
        print(name, flush=True)
        command = [str(exe), *map(str, args)]
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = subprocess.SW_HIDE
        p = subprocess.run(command, cwd=exe.parent, capture_output=True, timeout=90, startupinfo=si)
        (out / (name + ".json")).write_bytes(p.stdout)
        (out / (name + ".stderr")).write_bytes(p.stderr)
        item = report["runs"][name] = dict(command=command, exit=p.returncode)
        save()
        result = json.loads(p.stdout)
        item.update({k: result[k] for k in ("digest", "tick", "renderer", "error") if k in result})
        save()
        if error:
            check(p.returncode != 0 and result["error"]["code"] == error, name)
        else:
            check(p.returncode == 0, name)
        return result

    caps = play("capabilities", "--capabilities")
    check("--sun-shadows" in caps["flags"] and caps["sun_shadows"]["compiled"]
          and caps["sun_shadows"]["default"] == "off"
          and set(caps["sun_shadows"]["modes"]) == {"off", "auto", "dxr"}, "capabilities")
    play("strict", "--backend", "software", "--sun-shadows", "dxr", "--frames", "1",
         error="CAPABILITY_UNAVAILABLE")
    play("invalid", "--sun-shadows", "unknown", "--frames", "1", error="INVALID_ARGUMENT")
    play("headless", "--headless", "--sun-shadows", "dxr", "--ticks", "1", error="INVALID_ARGUMENT")
    for name, center in [*CENTERS.items(), ("removed", None)]:
        write(out / (name + ".asset.json"), content(center))
    states = {}

    def capture(name, asset, mode, backend="d3d12"):
        bmp = out / (name + ".bmp")
        args = ["--backend", backend, "--frames", "1", "--capture", bmp]
        if mode:
            args += ["--sun-shadows", mode]
        if asset:
            args += ["--content", out / (asset + ".asset.json")]
        if name == "left":
            args += ["--trace", out / "dxr.jsonl"]
        result = play(name, *args)
        renderer = result["renderer"]
        shadow = renderer["sun_shadows"]
        expected = "dxr" if mode in ("auto", "dxr") and backend == "d3d12" else "off"
        check(renderer["backend"] == backend and renderer["frames"] == 1 and result["tick"] == 1, name)
        check(shadow["requested"] == (mode or "off") and shadow["active"] == expected, name + " shadow")
        if mode == "auto" and expected == "off":
            check(shadow["reason"], name + " reason")
        else:
            check(shadow["reason"] is None, name + " unexpected downgrade")
        if expected == "dxr":
            stats = renderer["device"]["sun_dxr"]
            check(stats["tier"] == "1.1" and stats["shader_model"] == "6.5" and stats["frames"] == 1
                  and all(stats[k] > 0 for k in ("instances", "blas_count", "triangles", "bytes")), name)
        obs = result["observation"]
        check(obs["weather"] == "clear" and math.dist(obs["position_m"], (X0, Y0, 0)) < 1e-5
              and obs["yaw_rad"] == obs["pitch_rad"] == 0, name + " camera moved")
        check(result["digest"] == states.setdefault(asset, result["digest"]), name + " authority diverged")
        raw = bmp.read_bytes()
        check(raw[:2] == b"BM" and struct.unpack_from("<iiHH", raw, 18) == (960, -540, 1, 32)
              and len(raw) == 54 + 960*540*4 and sha256(raw).hexdigest() == renderer["capture"]["sha256"], name)
        return raw

    capture("fallback", None, "auto", "software")
    island = capture("island", None, None)
    check(island == capture("explicit-off", None, "off"), "default changed")
    dxr = capture("island-dxr", None, "dxr")
    report["island_changed_pixels"] = sum(island[i:i+3]!=dxr[i:i+3] for i in range(54,len(island),4))
    check(report["island_changed_pixels"] > 100, "no island shadow")
    images = {"off": capture("off", "left", "off")}
    for name in ("left", "right", "removed"):
        images[name] = capture(name, name, "auto" if name == "right" else "dxr")
    report["pixels"] = verify_pixels(images)
    save()
    for name, c in report["pixels"].items():
        check(c["lit"] > 1000 and (name == "removed" or c["shadow"] > 300)
              and c["wrong_lit"] == c["wrong_shadow"] == 0, f"{name} {c}")
    replay = play("replay", "--headless", "--replay", out / "dxr.jsonl")
    check(replay["replayed"] and replay["digest"] == states["left"] and replay["tick"] == 1, "replay")
    live = play("sequence", "--backend", "d3d12", "--sun-shadows", "dxr", "--frames", "16",
                "--trace", out / "sequence.jsonl")
    stats = live["renderer"]["device"]["sun_dxr"]
    check(stats["frames"] == 16 and stats["blas_count"] > 0 and stats["rebuilt_blas"] == 0,
          "static mesh acceleration structures not reused")
    again = play("sequence-replay", "--headless", "--replay", out / "sequence.jsonl")
    check(again["replayed"] and again["tick"] == live["tick"] and again["digest"] == live["digest"],
          "sequence replay mismatch")
    if identity:
        check(identity == package_identity(exe, index_path, pin), "player package changed during tests")
        report["package_unchanged"] = True
    report["passed"] = True
    save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--index", type=Path, help="M20 本機預覽的 packages/index.json")
    parser.add_argument("--index-sha256", help="從獨立可信管道取得的索引摘要")
    args = parser.parse_args()
    if (args.index is None) != (args.index_sha256 is None):
        parser.error("--index and --index-sha256 must be provided together")
    run(args.exe.resolve(), args.out.resolve(), args.index, args.index_sha256)
