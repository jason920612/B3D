"""Record M06-A05/A06 with a private workspace and freshly linked native observer."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import struct
import subprocess
from tempfile import mkdtemp

ROOT = Path(__file__).resolve().parents[1]
TESTS = ("ecs", "graph", "codec", "store")


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def digest(data):
    return sha256(data).hexdigest()


def execute(folder, args):
    done = subprocess.run(args, cwd=folder, stdout=subprocess.PIPE)
    if done.returncode:
        print(done.stdout.decode(errors="replace"))
        done.check_returncode()
    return done.stdout


def baseline(folder, build):
    outputs = {}
    for test in TESTS:
        exe = build / (test + "_test.exe")
        raw = execute(folder, [exe])
        (folder / (test + ".log")).write_bytes(raw)
        outputs[test] = dict(exe=digest(exe.read_bytes()), stdout=digest(raw))
        if test == "graph":
            check(b"A -> B field=counter.value" in raw, "missing graph rejection")
            outputs[test]["trace"] = raw.decode().splitlines()
        else:
            outputs[test]["trace"] = json.loads(raw)
    e, c, s = (outputs[key]["trace"] for key in ("ecs", "codec", "store"))
    check(e["slot_reused"] and e["digest_before_rejections"] == e["digest_after_rejections"], "ECS")
    check(c["original_verified"] and c["optional_payload"] == "ff0001a5", "codec")
    check(s["read_back"]["tick"] == s["manifest"]["tick"] == 60 and
          s["interrupted"]["stage"] == "before_publish", "store")
    return outputs


def ecs(data):
    states = [data[k] for k in ("initial", "after_attach", "after_delete", "after_reuse")]
    check(all(row["tower_id"] == "tower" and row["tower"] == states[0]["tower"] for row in states),
          "surviving handle changed")
    check(data["expired_view"]["reason"] == "ecs.expired_view", "old view")
    check(data["old_lamp"]["slot"] == data["new_lamp"]["slot"] and
          data["old_lamp"]["generation"] < data["new_lamp"]["generation"], "slot reuse")
    lamp = {"id": "spawn/1", "values": {"counter": 8}}
    new = {"id": "spawn/2", "values": {"counter": 5}}
    plain = {"id": "tower", "values": {"counter": 0}}
    lit = {"id": "tower", "values": {"counter": 0, "lit": 1}}
    check([s["query"] for s in states] == [[lamp, plain], [lamp, lit], [lit], [new, lit]], "projections")
    canonical = json.dumps(data["state"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    final = digest(canonical.encode())
    check(final == states[-1]["snapshot_sha256"], "snapshot digest")
    for case, prefix in (("stale_handle", "ecs.stale_handle"), ("parent_cycle", "ecs.parent_cycle:"),
                         ("graph_cycle", "dependency cycle:"), ("write_write", "unordered access:"),
                         ("write_read", "unordered access:")):
        record = data[case]
        reason = record["error"]["reason"]
        check(record["before"] == record["after"] == final and reason.startswith(prefix), case)
        if case.startswith("write_"):
            match = re.fullmatch(r"unordered access: (\S+) -> (\S+) field=(\S+)", reason)
            target = "B" if case == "write_write" else "view"
            check(match and match.groups() == ("A", target, "counter.value"), case)
            record["edge"] = dict(zip(("from", "to", "field"), match.groups()))
    check(data["ordered"] == ["B", "view", "A"], "declared order not followed")


def field_offset(block, wanted):
    check(block[:4] == b"B3DS" and digest(block[:-64]).encode() == block[-64:], "block integrity")
    offset = 20
    while offset < len(block) - 64:
        field, length = struct.unpack_from("<II", block, offset)
        if field == wanted:
            return offset
        offset += 8 + length
    raise ValueError("missing optional field")


def store(data, folder, probe):
    snapshots = folder / "data" / "snapshots"
    manifest = data["manifest"]
    key, sid = manifest["digest"], manifest["snapshot_id"]
    original = snapshots / (key + ".bin")
    index = snapshots / (key + ".json")
    block, text = original.read_bytes(), index.read_bytes()
    check(json.loads(text) == manifest and digest(block) == key and len(block) == manifest["bytes"], "manifest")
    check(data["head_before"] == data["head_after"], "head changed")
    fail = data["interrupted"]
    orphan_id = fail["details"]["snapshot_id"]
    check(fail["code"] == "EXECUTION_FAILED" and fail["details"]["stage"] == "before_publish"
          and orphan_id != sid and data["unpublished_read"]["code"] == "NOT_FOUND", "interruption")
    orphan = orphan_id.removeprefix("snap-")
    check(not any((snapshots / (orphan + suffix)).exists() for suffix in (".bin", ".json")), "orphan")
    data["original_hex"] = block.hex()
    data["manifest_sha256"] = digest(text)
    data["interrupted"]["files_after"] = sorted(p.name for p in snapshots.glob(orphan + ".*"))
    data["copies"] = {}
    data["reads"] = {}

    def verify_original(label):
        check(original.read_bytes() == block and index.read_bytes() == text, "original overwritten")
        result = json.loads(execute(folder, [probe, "read", sid]))
        check(result["read_back"] == data["head_before"] and result["encoded_sha256"] == key, label)
        data["reads"][label] = result

    verify_original("after_interruption")
    pos = field_offset(block, 900)
    check(block[pos+8:pos+12].hex() == data["head_before"]["$b3d.raw.900"] == "00f0ff02", "payload")
    altered = bytearray(block[:-64])
    altered[pos + 3] |= 128
    required = bytes(altered) + digest(altered).encode()
    for label, copy, mutation, reason, expected in [
            ("truncated", block[:len(block)//2], len(block)//2, "length", 16),
            ("incompatible", required, pos + 3, "unknown_required", pos)]:
        # 讓副本擁有獨立索引。外層摘要正確，錯誤位置需由原生解碼器給出。
        h = digest(copy)
        fork = dict(manifest, digest=h, snapshot_id="snap-" + h, bytes=len(copy))
        with (snapshots / (h + ".bin")).open("xb") as stream:
            stream.write(copy)
        with (snapshots / (h + ".json")).open("xb") as stream:
            stream.write(json.dumps(fork, sort_keys=True, separators=(",", ":")).encode())
        error = json.loads(execute(folder, [probe, "reject", fork["snapshot_id"]]))
        check(error["code"] == "EXECUTION_FAILED" and error["details"]["reason"] == reason and
              error["details"]["offset"] == expected, error)
        if label == "incompatible":
            check(error["details"]["field_id"] == 900, "wrong field")
        data["copies"][label] = dict(manifest=fork, mutation_offset=mutation, block_hex=copy.hex(), error=error)
        verify_original("after_" + label)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", required=True, type=Path, help="Trusted MSVC Release M6 CMake directory")
    build = parser.parse_args().build.resolve(strict=True)
    folder = Path(mkdtemp(prefix="core-proof-", dir=build.parent))
    print(folder, flush=True)
    src = ROOT / "game"
    cache = dict(re.findall(r"^([A-Z0-9_]+):\w+=(.*)$", (build / "CMakeCache.txt").read_text(encoding="utf8"), re.M))
    check(Path(cache["CMAKE_HOME_DIRECTORY"]).resolve() == src and cache["CMAKE_BUILD_TYPE"] == "Release"
          and cache["B3D_RENDER"] == cache["B3D_MODULES"] == "OFF", "expected this checkout's M6 Release build")
    compiler = Path(cache["CMAKE_CXX_COMPILER"])
    keys = [*sorted((src / "src").glob("*.cpp")), *sorted((src / "src").glob("*.hpp")),
            *(src / "tests" / (test + "_test.cpp") for test in TESTS),
            src / "vendor/nlohmann/json.hpp", src / "CMakeLists.txt", ROOT / "tests/m6_proof.cpp", Path(__file__)]
    def fingerprint():
        return {p.relative_to(ROOT).as_posix(): digest(p.read_bytes()) for p in keys}
    inputs = fingerprint()
    execute(folder, ["cmake", "--build", build, "--parallel", "1", "--target", *(t + "_test" for t in TESTS)])
    probe = folder / "m6_proof.exe"
    execute(folder, [compiler, "/nologo", "/std:c++latest", "/EHsc", "/MT", "/utf-8", "/permissive-",
                     "/Zc:__cplusplus", "/DNOMINMAX", "/DWIN32_LEAN_AND_MEAN", "/I", src / "src",
                     "/I", src / "vendor", ROOT / "tests/m6_proof.cpp", build / "b3d_core.lib",
                     "bcrypt.lib", "advapi32.lib", "/link", "/Brepro"])
    result = dict(tests=baseline(folder, build), sources=inputs, observer_sha256=digest(probe.read_bytes()),
                  compiler_sha256=digest(compiler.read_bytes()), core_sha256=digest((build / "b3d_core.lib").read_bytes()))
    result.update(json.loads(execute(folder, [probe])))
    ecs(result["M06-A05"])
    store(result["M06-A06"], folder, probe)
    check(inputs == fingerprint(), "source changed during run")
    with (folder / "report.json").open("x", encoding="utf8", newline="\n") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print("M06-A05, M06-A06 OK")


if __name__ == "__main__":
    main()
