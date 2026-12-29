"""M07 單檔 HLSL 建置器。先驗證所有目標，最後才寫入清單。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

TOOLS = {
    "dxc.exe": "3E5D38EF9DA6CE20A62EE77B60D7EC750899788EC80EA03D9B861CBC097C8692",
    "dxcompiler.dll": "8C143A53951B9109D40AE8EF530DE4340A24A539E272C34CF38B7BA2F9621FFE",
    "spirv-val.exe": "EA84BD4B277F344D57FD05971603189DF00B33184010D968BFD648BB46B61A82",
    "spirv-cross.exe": "6702F1D74B2AAFF02CFF452F7C96BDDB947B8D93FEE24AF6AF0DF2692C2E0EA9",
}
ENTRIES = {"vs": "VSMain", "ps": "PSMain"}
TARGETS = {"d3d12": "dxil", "vulkan": "spv"}
VERTEX = "POSITION NORMAL TEXCOORD MODEL0 MODEL1 MODEL2 MODEL3 INORMAL0 INORMAL1 INORMAL2 COLOR ID LAYER".split()
INTERFACE = {
    "vertices": list(zip(VERTEX, ["vec3", "vec3", "vec2"] + ["vec4"] * 8 + ["uint"] * 2)),
    "attachments": list(zip([f"SV_Target{i}" for i in range(5)], ["vec4", "float", "vec4", "uint", "vec4"])),
    "formats": ["RGBA16F", "R32F", "RGBA16F", "R32_UINT", "RGBA8_UNORM"],
    "bindings": {"b0": 0, "t0": 1, "s0": 2},
    "constants": [("vp", "row_major float4x4", 0), ("forward", "float4", 64), ("light", "float4", 80),
                  ("lampPosition", "row_major float4x4", 96), ("lampIntensity", "row_major float4x4", 160)],
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check(valid, diagnostic):
    if not valid:
        raise ValueError(diagnostic)


def verify_spirv(stage, info):
    # DXC 將 HLSL 矩陣轉置映射，row_major 反射為 SPIR-V ColMajor。
    expected = {"entryPoints", "types", "inputs", "outputs", "ubos"}
    if stage == "ps":
        expected |= {"separate_images", "separate_samplers"}
        for kind, ty, binding in [("separate_images", "texture2DArray", 1), ("separate_samplers", "sampler", 2)]:
            item, = info[kind]
            check(item["type"] == ty and item["set"] == 0 and item["binding"] == binding and "array" not in item, kind)
    check(info.keys() == expected, "unexpected descriptor class")
    buf, = info["ubos"]
    check(buf["block_size"] == 224 and buf["binding"] == buf["set"] == 0 and "array" not in buf, "Constants binding/size")
    check(info["types"][buf["type"]]["members"] == [
        {"name": "vp", "offset": 0, "type": "mat4", "matrix_stride": 16},
        {"name": "forward", "offset": 64, "type": "vec4"},
        {"name": "light", "offset": 80, "type": "vec4"},
        {"name": "lampPosition", "offset": 96, "type": "mat4", "matrix_stride": 16},
        {"name": "lampIntensity", "offset": 160, "type": "mat4", "matrix_stride": 16},
    ], "Constants offset/matrix")
    for field, prefix in [("inputs", "in.var."), ("outputs", "out.var.")]:
        rows = sorted(info[field], key=lambda row: row["location"])
        check(all(r["location"] == i and "array" not in r for i, r in enumerate(rows)), field)
        signature = [(r["name"].removeprefix(prefix), r["type"]) for r in rows]
        if (stage == "vs") == (field == "inputs"):
            check(signature == INTERFACE["vertices" if stage == "vs" else "attachments"], field)
        else:
            varying = signature
    return varying


def verify_dxil(stage, dump):
    definitions, resources = dump.split("; Resource Bindings:")
    fields = re.findall(r";\s+((?:row_major )?float\w*) (\w+);\s+; Offset:\s+(\d+)", definitions)
    check([(name, ty, int(off)) for ty, name, off in fields] == INTERFACE["constants"]
          and re.search(r"} Constants;\s+; Offset:\s+0 Size:\s+224\b", definitions), "Constants offset/matrix")
    bindings = []
    for line in resources.splitlines()[4:]:
        if line.strip() == ";":
            break
        bindings.append(line[1:].split())
    expected = [["Constants", "cbuffer", "NA", "NA", "CB0", "cb0", "1"]]
    if stage == "ps":
        expected += [["bilinear", "sampler", "NA", "NA", "S0", "s0", "1"],
                     ["albedo", "texture", "f32", "2darray", "T0", "t0", "1"]]
    check(bindings == expected, "descriptor layout")
    for field in ("Input", "Output"):
        rows = definitions.split(f"; {field} signature:")[1].splitlines()[4:]
        signature = []
        for line in rows:
            if line.strip() == ";":
                break
            name, index, mask, reg, _, ty = line[1:].split()[:6]
            signature.append((name, index, mask, reg, ty))
        if (stage == "vs") == (field == "Input"):
            layout = INTERFACE["vertices" if stage == "vs" else "attachments"]
            expected = []
            for i, (name, ty) in enumerate(layout):
                mask = "xyzw"[:int(ty[-1])] if ty.startswith("vec") else "x"
                expected.append((name.rstrip("0123456789"), name[-1] if name[-1].isdigit() else "0",
                                 mask, str(i), "uint" if ty == "uint" else "float"))
            check(signature == expected, field)
        else:
            varying = signature
    return varying


def build(output, request):
    source = Path(__file__).with_name("baseline.hlsl").read_bytes()
    if "source" in request:
        source = request["source"].encode()
    check(len(source) <= 65536 and b"\0" not in source, "invalid source size/encoding")
    # 禁用包含檔及能改寫來源路徑的指示詞。只有定義、條件和錯誤指示詞可用。
    for i, line in enumerate(source.decode("utf-8").splitlines(), 1):
        if "#" in line or "%:" in line or "??=" in line:
            check(re.fullmatch(r"\s*#\s*(if|else|elif|endif|ifdef|ifndef|define|undef|error)\b[^#%?\\]*", line),
                  f"baseline.hlsl:{i}:1: unsupported directive")
    sha = digest(source)
    check(request.get("source_digest", "builtin") == sha or
          ("source" not in request and request.get("source_digest", "builtin") == "builtin"), "source_digest mismatch")
    check(sorted(request.get("entries", ENTRIES.values())) == sorted(ENTRIES.values()), "entries")
    backends = sorted(request.get("backends", TARGETS.keys()))
    check(backends and len(set(backends)) == len(backends) and set(backends) <= TARGETS.keys(), "backends")
    check(not request.get("activate") or len(backends) == 2, "activation requires both backends")
    defines = request.get("defines", {})
    check(isinstance(defines, dict) and len(defines) <= 32, "defines")
    flags = []
    for name, value in sorted(defines.items()):
        check(re.fullmatch("[A-Za-z_][A-Za-z_0-9]{0,63}", name) and isinstance(value, str)
              and re.fullmatch("[A-Za-z0-9_.+-]{1,64}", value), "invalid define")
        flags += ["-D", f"{name}={value}"]

    tools = Path(os.environ["VULKAN_SDK"]) / "Bin"
    for name, locked in TOOLS.items():
        check(digest((tools / name).read_bytes()).upper() == locked, f"tool digest mismatch: {name}")
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        (work / "baseline.hlsl").write_bytes(source)

        def run(tool, *args):
            result = subprocess.run([tools / tool, *args], cwd=work, stdin=subprocess.DEVNULL,
                                    capture_output=True, timeout=10)
            diagnostic = result.stderr.decode(errors="replace").strip()
            check(result.returncode == 0, diagnostic[:4096] or f"{tool} exited {result.returncode}")
            return result.stdout.decode(errors="replace").strip(), diagnostic

        manifest = dict(source_digest=sha, includes=[], defines=defines, entries=list(ENTRIES.values()),
                        compiler=run("dxc.exe", "--version")[0], tools=TOOLS, interface=INTERFACE,
                        builder_digest=digest(Path(__file__).read_bytes()), outputs={})
        for backend in backends:
            varying = {}
            for stage, entry in ENTRIES.items():
                filename = stage + "." + TARGETS[backend]
                args = ["baseline.hlsl", "-E", entry, "-T", stage + "_6_0", "-HV", "2021",
                        "-WX", "-Zpr", "-O3", "-Fo", filename, *flags]
                if backend == "vulkan":
                    args += ["-spirv", "-fvk-use-dx-layout", "-fspv-target-env=vulkan1.3",
                             "-fvk-t-shift", "1", "0", "-fvk-s-shift", "2", "0"]
                _, diagnostic = run("dxc.exe", *args)
                data = (work / filename).read_bytes()
                check(len(data) <= 1048576, "output too large")
                try:
                    if backend == "vulkan":
                        validator = "spirv-val --target-env vulkan1.3"
                        run("spirv-val.exe", "--target-env", "vulkan1.3", filename)
                        reflection = run("spirv-cross.exe", filename, "--reflect")[0]
                        varying[stage] = verify_spirv(stage, json.loads(reflection))
                    else:
                        validator = "DXC default DXIL validation"
                        check(data[:4] == b"DXBC" and any(data[4:20]), "unsigned DXIL")
                        reflection = run("dxc.exe", "-dumpbin", filename)[0]
                        varying[stage] = verify_dxil(stage, reflection)
                except (ValueError, KeyError, IndexError) as err:
                    raise ValueError(f"baseline.hlsl:1:1: {entry} reflection mismatch: {err}") from err
                manifest["outputs"][filename] = dict(sha256=digest(data), args=args, diagnostics=diagnostic,
                                                     validator=validator, reflection_digest=digest(reflection.encode()))
            check(varying["vs"] == varying["ps"], "stage linkage mismatch")
        manifest["shader_digest"] = digest(json.dumps(manifest, sort_keys=True).encode())
        for filename in manifest["outputs"]:
            (output / filename).write_bytes((work / filename).read_bytes())
        (output / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--request", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    try:
        build(args.output, json.loads(args.request.read_bytes()) if args.request else {})
    except Exception as error:
        (args.output / "diagnostic.txt").write_text(str(error), encoding="utf-8")
        raise
