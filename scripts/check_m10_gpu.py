"""在獨立目錄用相同輸入檢查玩家實際後端、畫面及無 GPU 回放。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile


def require(test, message):
    if not test:
        raise RuntimeError(message)


def check(binary, root, backends, full):
    directory = root / "離線 玩家"
    directory.mkdir()
    player = directory / binary.name
    shutil.copy2(binary, player)
    options = {}
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = subprocess.SW_HIDE
        options["startupinfo"] = si

    def run(label, *args):
        command = [player, *args]
        result = subprocess.run(command, capture_output=True, cwd=directory, timeout=600, **options)
        (root / (label + ".json")).write_bytes(result.stdout)
        (root / (label + ".stderr")).write_bytes(result.stderr)
        require(result.returncode == 0, f"{label} {result.stdout!r} {result.stderr!r}")
        return json.loads(result.stdout)

    def verify_frame(data, bitmap, backend):
        renderer = data["renderer"]
        capture = renderer["capture"]
        require(renderer["backend"] == backend and capture["backend"] == backend, renderer)
        require(not renderer["fallbacks"] and capture["hud"], renderer)
        if backend != "software":
            require(renderer["device"], renderer)
        raw = bitmap.read_bytes()
        w, h = struct.unpack_from("<ii", raw, 18)
        require(raw[:2] == b"BM" and (w, -h) == (capture["width"], capture["height"]), capture)
        require(hashlib.sha256(raw).hexdigest() == capture["sha256"], "圖檔摘要不符")
        require(len(set(raw[54::4])) > 16, "畫面藍色通道缺少預期變化")
        return renderer

    capabilities = run("capabilities", "--capabilities")
    trace = root / "inputs.jsonl"
    # Make and replay the control track before installing any GPU assets.
    baseline = run("software", "--backend", "software", "--frames", "4",
                   "--capture", root / "software.bmp", "--trace", trace)
    report = {"software": verify_frame(baseline, root / "software.bmp", "software")}
    auto = run("fallback", "--backend", "auto", "--frames", "1")
    require(auto["renderer"]["backend"] == "software" and auto["renderer"]["fallbacks"],
            "缺少著色器時未回報軟體備援")
    report["fallback"] = auto["renderer"]
    if full:
        trace = root / "full.jsonl"
        baseline = run("full", "--headless", "--trace", trace, "--save", root / "full.save")
        restored = run("restore", "--headless", "--load", root / "full.save")
        require(baseline["policy"]["done"] and baseline["observation"]["returned"] and
                baseline["observation"]["rewards"] == 1 and restored["digest"] == baseline["digest"],
                "離線玩家未完成往返或讀檔失敗")
    headless = run("headless", "--headless", "--replay", trace)
    require(headless["renderer"]["backend"] == "none" and headless["digest"] == baseline["digest"], headless)
    report["headless"] = headless["renderer"]
    (directory / "shaders").mkdir()
    for backend in backends:
        require(backend in capabilities["backends"], f"未編入 {backend}")
        for stage in ("vs", "ps"):
            shader = stage + (".dxil" if backend == "d3d12" else ".spv")
            shutil.copy2(binary.parent / "shaders" / shader, directory / "shaders" / shader)
        bitmap = root / (backend + ".bmp")
        data = run(backend, "--backend", backend, "--replay", trace, "--capture", bitmap)
        require(data["replayed"] and data["digest"] == baseline["digest"], data)
        report[backend] = verify_frame(data, bitmap, backend)
    report.update(binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(), full=full,
                  digest=baseline["digest"], tick=baseline["tick"])
    (root / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path(".runtime/m10/frames"))
    parser.add_argument("--full", action="store_true", help="完整回放自主玩家，含離線存讀檔")
    parser.add_argument("--backends", nargs="+", choices=["d3d12", "vulkan"],
                        default=["d3d12", "vulkan"] if os.name == "nt" else ["vulkan"])
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix="gpu-", dir=args.out.resolve()))
    print(output, flush=True)
    check(args.binary.resolve(strict=True), output, args.backends, args.full)
