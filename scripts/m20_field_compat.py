"""Recheck eight shared-host field rehearsals. Never issue or accept a qualification."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import m20_field_native, m20_host_tools as tools, m20_independent as field
from scripts.m20_readiness import BACKENDS, HEX, inventory, require


def shared_machine(folder, run):
    records = []
    for stage in ("before", "after"):
        path, pin = folder / (stage + ".json"), run[stage + "_sha256"]
        _, record = field.pin_file(path, pin)
        checks = inventory(run["platform"], (path, pin), run["release_id"], run["index_sha256"])
        require(checks["status"] == "measured" and record["shared_host"] is True, "shared_host_required")
        records.append(record)
    before, after = records
    require(field.timestamp(run["started_at"]) <= field.timestamp(before["measured_at"])
            <= field.timestamp(after["measured_at"]) <= field.timestamp(run["finished_at"]), "field_interval")
    require(field.identity(before) == field.identity(after)
            and all(before[k] == after[k] for k in ("tools", "environment"))
            and all(before["storage"][k] == after["storage"][k] for k in ("filesystem", "total_bytes")),
            "field_host_drift")
    try:
        field.check_machine(folder, run, run, {})
    except ValueError as exc:
        if str(exc) != "field_not_independent":
            raise
    else:
        raise ValueError("shared_host_admitted")
    return before["environment"]


def inspect(folder, index, path, pin, seen, *, supplemental=False):
    raw = field.read_plain(folder / "run.json")
    run = field.unique(raw)
    mode, platform = run["mode"], run["platform"]
    require(run["schema"] == "b3d.field.1" and run["index_sha256"] == pin
            and run["release_id"] == index["release_id"] and (mode, platform) in field.m20.MATRIX
            and run["graphics"] is (mode in ("editor", "player")), "field_binding")
    require(HEX.fullmatch(run["challenge"]) and run["challenge"] not in seen, "field_challenge")
    seen.add(run["challenge"])
    environment = shared_machine(folder, run)
    ev = folder / "host" / "evidence"
    hashes = field.verify_raw(ev, run["host_checksums_sha256"])
    row = field.package(index, mode, platform)
    manifest = field.m20.archive.verify(path.parent / row["filename"], row)
    product = {k: row[k] for k in ("artifact_id", "build_id", "manifest_digest")}
    extension = {}
    if mode == "editor":
        streams = field.verify_editor_sidecar(manifest, platform, index, path)
        require((ev / "editor-extra").exists() == supplemental, "field_editor_kit")
        if supplemental:
            _, host = field.pin_file(folder / "before.json", run["before_sha256"])
            observed = field.editor_extra(ev, path, {**run, **product}, host, hashes, streams)
            require(not observed["interactive_editor_viewport"] and not observed["independent_editor_stream"],
                    "shared_editor_admitted")
            extension.update(editor_extra=observed, editor_stream_required=streams)
    rejection, editor_ticks = None, {}
    if mode in ("server", "player"):
        try:
            routes, proof = m20_field_native.inspect(ev, {**run, **product}, hashes, index)
        except ValueError as exc:
            # WSL software rendering is visible as a failed hardware observation.
            if (mode, platform, environment, str(exc)) != ("player", "linux-x64", "wsl", "field_vulkan"):
                raise
            dev = m20_field_native.read(ev, "vulkan.json")["renderer"]["device"]
            require(dev["software_adapter"] is True and dev["device_type"] == 4 and dev["driver"] == "llvmpipe"
                    and re.fullmatch(r"\d+\.\d+(?:\.\d+)?", dev["api"])
                    and tuple(map(int, dev["api"].split("."))) >= (1, 3), "field_vulkan")
            rejection, routes, proof = str(exc), {"vulkan": {"hardware": False}}, None
    else:
        result = tools.verify(ev, path, run["challenge"], mode, platform)
        require(result["passed"] is True and all(result[k] == v for k, v in product.items()), "field_product")
        routes, proof = result["routes"], hashes[result["freshness"]]
        if mode == "editor":
            for backend in routes:
                editor_ticks[backend] = {
                    name: m20_field_native.read(ev / "gpu" / backend, name + ".json")["tick"]
                    for name in ("before", "before-off", "after", "after-off")
                }
                require(all(type(t) is int and t > 0 for t in editor_ticks[backend].values()), "field_tick")
    require(set(routes) == (set(BACKENDS[platform]) if run["graphics"] else set()), "field_routes")
    return dict(platform=platform, mode=mode, environment=environment, artifact_id=row["artifact_id"],
                run_sha256=sha256(raw).hexdigest(), proof_sha256=proof, raw_file_count=len(hashes),
                before_sha256=run["before_sha256"], after_sha256=run["after_sha256"],
                host_checksums_sha256=run["host_checksums_sha256"], observation_rejection=rejection,
                backend_hardware={k: v["hardware"] for k, v in routes.items()}, editor_ticks=editor_ticks,
                shared_host=True, machine_rejection="field_not_independent", **extension)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--index-sha256", required=True)
    parser.add_argument("--kit", type=Path, required=True)
    parser.add_argument("--kit-root", type=Path, required=True, help="Unmodified extracted field ZIP directory")
    parser.add_argument("--kit-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("folders", type=Path, nargs=len(field.m20.MATRIX))
    args = parser.parse_args()
    require(tools.hashfile(args.kit) == args.kit_sha256, "field_kit_digest")
    with ZipFile(args.kit) as kit:
        names = ["scripts/" + name for name in tools.KIT + tools.NATIVE] + ["README.md", "M20_HOST_TOOLS.md"]
        supplemental = "scripts/m20_field_editor_extra.py" in kit.namelist()
        if supplemental:
            names += ["scripts/" + name for name in tools.SUPPLEMENTAL]
            names += ["M20_FIELD_EDITOR.md", "M20_FIELD_NETWORK.md"]
        require(sorted(kit.namelist()) == sorted(names), "field_kit_inventory")
        for name in names:
            require(kit.read(name) == field.read_plain((args.kit_root / name).absolute()), "field_kit_source")
    index = field.read_index(args.index, args.index_sha256)
    seen = set()
    rows = [inspect(p.absolute(), index, args.index, args.index_sha256, seen, supplemental=supplemental)
            for p in args.folders]
    rows.sort(key=lambda r: (r["mode"], r["platform"]))
    require([(r["mode"], r["platform"]) for r in rows] == sorted(field.m20.MATRIX), "field_matrix")
    report = dict(schema="b3d.field.compat.1", release_id=index["release_id"], index_sha256=args.index_sha256,
                  kit_sha256=args.kit_sha256, shared_host=True, independent_host_verified=False,
                  clean_host_verified=False, external_distribution=False, rows=rows)
    with args.output.open("xb") as stream:
        stream.write((json.dumps(report, indent=2, sort_keys=True) + "\n").encode())
    print(tools.hashfile(args.output))


if __name__ == "__main__":
    main()
