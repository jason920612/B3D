"""Read-only M20 readiness matrix. Never launches a binary or changes a channel."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import B3DError, m20, m20_evidence as evidence

PLATFORMS = ("windows-x64", "linux-x64")
BACKENDS = {"windows-x64": ("d3d12", "vulkan"), "linux-x64": ("vulkan",)}
CAPABILITIES = {"player": ("launch", "play", "connect"), "server": ("launch", "connect"),
                "sdk": ("launch", "develop"), "editor": ("launch", "edit", "play")}
HEX = re.compile(r"[a-f0-9]{64}")
STREAM_REPORTS = {f"evidence/editor-stream-{system}.json" for system in ("windows", "linux")}


def require(ok, code):
    if not ok:
        raise ValueError(code)


def pin_file(path, expected):
    require(HEX.fullmatch(expected.lower()), "invalid_digest")
    with path.open("rb") as stream:
        raw = stream.read(16 * 1024**2 + 1)
    require(len(raw) <= 16 * 1024**2 and sha256(raw).hexdigest() == expected.lower(), "digest_mismatch")
    return raw, evidence._parse(raw, path.name)


def copy_bundle(source, output, manifest, manifest_sha):
    """Bind external QA summary as checked.json, without editing the original evidence tree."""
    raw, summary = pin_file(manifest, manifest_sha)
    require(summary.get("external_distribution") is False, "expected_local_summary")
    index_sha = summary["evidence_sha256"]["packages/index.json"]
    _, index = pin_file(source / "packages/index.json", index_sha)
    rid = index["release_id"]
    require(summary["release_id"] == rid and index["external_distribution"] is False and
            m20.digest({k: v for k, v in index.items() if k != "release_id"}) == rid, "index_identity")
    expected = {(p, s) for p in CAPABILITIES for s in PLATFORMS}
    require(len(index["packages"]) == len(expected) and
            {(r["product"], r["platform"]) for r in index["packages"]} == expected, "product_matrix")
    # Copy only allow-listed names. Missing files must be handled per cell by the existing verifier.
    bundle = evidence.Bundle(source, index)
    names = set(evidence._reports()) | (STREAM_REPORTS & set(summary["evidence_sha256"]))
    for product, platform in expected:
        suffix = ".zip" if platform == "windows-x64" else ".tar.gz"
        names.add(f"packages/b3d-{product}-{platform}{suffix}")
    for short in ("win", "linux"):
        for prefix in ("host-", "host-server-"):
            names.update(f"{prefix}{short}/{name}" for name in evidence._host_files() | {"SHA256SUMS"})
        names.update(f"lamp-{short}/{phase}.bmp" for phase in ("before", "after"))
        names.update(f"route-{short}/{backend}.bmp" for backend in ("vulkan", "d3d12"))
    for name in sorted(names):
        try:
            path = bundle.path(name)
        except evidence.Issue as exc:
            if exc.row["code"] == "missing":
                continue
            raise
        dest = output / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
    (output / "checked.json").write_bytes(raw)
    return index, summary, evidence.verify(output, index, manifest_sha.lower())


def text_value(value):
    return isinstance(value, str) and bool(value.strip())


def number(value, minimum=1):
    return type(value) is int and value >= minimum


def inventory(platform, provided, rid, index_sha):
    result = dict(platform=platform, status="missing", clean_host_verified=False,
                  independent_host_verified=False, reasons=[], unknown_fields=[])
    if provided is None:
        result["reasons"].append("inventory_missing")
        return result
    path, pin = provided
    try:
        _, data = pin_file(path, pin)
        require(data["schema"] == "b3d.machine.1" and data["platform"] == platform, "inventory_identity")
        require(data["release_id"] == rid and data["index_sha256"] == index_sha, "inventory_release")
        require(data["clean_host_verified"] is False and data["gpu"]["hardware_backend_verified"] is False
                and all(data.get(k, False) is False for k in ("external_distribution", "stable", "independent_host_verified")),
                "unsupported_host_claim")
        env, shared = data["environment"], data["shared_host"]
        require(env in ("native", "wsl", "unknown") and (shared is None or type(shared) is bool),
                "inventory_scope")
        require(env != "wsl" or (shared is True and platform == "linux-x64"), "wsl_scope")
        measured = datetime.fromisoformat(data["measured_at"].replace("Z", "+00:00"))
        require(measured.utcoffset() == timezone.utc.utcoffset(None), "inventory_time")
        cpu, gpu, os_info = data["cpu"], data["gpu"], data["os"]
        storage, memory = data["storage"], data["memory"]
        tools, libraries = data["tools"], data["libraries"]
        require(all(isinstance(d, dict) for d in (cpu, gpu, os_info, storage, memory, tools, libraries)),
                "inventory_fields")
        require(os_info["arch"] == "x86_64", "inventory_arch")
        require(("windows" in os_info["name"].lower()) == (platform == "windows-x64"), "inventory_os")
        require(("microsoft" not in os_info["kernel"].lower() and "wsl" not in os_info["kernel"].lower())
                or env == "wsl", "inventory_kernel")
        require(all(type(gpu[k]) is bool for k in ("d3d12_loader", "vulkan_loader")), "inventory_loader")
        require(all(v is None or text_value(v) for v in tools.values()), "inventory_tool")
        require(all(v is None or (isinstance(v, dict) and HEX.fullmatch(v["sha256"])
                                  and (v["version"] is None or text_value(v["version"])))
                    for v in libraries.values()), "inventory_library")
        require(isinstance(gpu["adapters"], list) and all(isinstance(g, dict) for g in gpu["adapters"]),
                "inventory_gpu")
        require(all(a.get("name") is None or text_value(a["name"]) for a in gpu["adapters"]), "adapter_name")
        require(isinstance(cpu["instructions"], list) and all(text_value(v) for v in cpu["instructions"]),
                "inventory_isa")
        storage_ok = number(storage["total_bytes"]) and number(storage["available_bytes"], 0)
        if storage_ok:
            require(storage["available_bytes"] <= storage["total_bytes"], "inventory_storage")
        known = {
            "os": all(text_value(os_info.get(k)) for k in ("name", "version", "kernel")),
            "cpu": text_value(cpu.get("model")) and number(cpu.get("logical_processors")),
            "instructions": bool(cpu["instructions"]), "memory": number(memory.get("total_bytes")),
            "storage": storage_ok and text_value(storage.get("filesystem")),
            "graphics_driver": bool(gpu["adapters"]) and all(
                text_value(a.get("driver_version")) and text_value(a.get("name")) for a in gpu["adapters"]),
            "libraries": bool(libraries) and all(isinstance(v, dict) and HEX.fullmatch(v.get("sha256") or "")
                                                 for v in libraries.values()),
            "tool_versions": any(text_value(v) for v in tools.values())
        }
        require(all(known[k] for k in ("os", "cpu", "memory", "storage")), "inventory_baseline")
        result.update(status="measured", sha256=pin.lower(), measured_at=data["measured_at"],
                      environment=env, shared_host=shared,
                      unknown_fields=sorted(k for k, yes in known.items() if not yes),
                      os_version=os_info["version"], kernel=os_info["kernel"],
                      cpu=cpu.get("model"), memory_bytes=memory.get("total_bytes"),
                      graphics=[a.get("name") for a in gpu["adapters"]],
                      tool_versions={k: v for k, v in tools.items() if text_value(v)},
                      loaders={b: gpu.get(b + "_loader") for b in BACKENDS[platform]})
        if shared is True:
            result["reasons"].append("shared_host")
        if env != "native":
            result["reasons"].append("wsl" if env == "wsl" else "host_type_unknown")
        # A separate snapshot has no session-level binding to the QA run.
        result["reasons"].append("inventory_not_attested_by_run")
    except (TypeError, AttributeError, ValueError, KeyError, OSError, evidence.Issue) as exc:
        result["status"] = "mismatch"
        result["reasons"] = [str(exc) if type(exc) is ValueError and
                             re.fullmatch("[a-z_]+", str(exc)) else "inventory_invalid"]
    return result


def graphics_route(route, trace, backend, mission, measured):
    run, restored = route["runs"][backend], route["runs"][backend + "-restore"]
    renderer = run["renderer"]
    device = renderer["device"]
    api = device["api"]
    require(device["backend"] == renderer["backend"] == renderer["capture"]["backend"] == backend and
            device["available"] is True and text_value(device["name"]), "backend_identity")
    if backend == "vulkan":
        require(re.fullmatch(r"\d+\.\d+(?:\.\d+)?", api) and
                tuple(map(int, api.split(".")[:2])) >= (1, 3), "vulkan_version")
    else:
        require(api == "D3D12", "d3d12_version")
    require(run["code"] == restored["code"] == 0 and run["tick"] == restored["tick"] == 5207 and
            run["digest"] == restored["digest"] == mission and renderer["frames"] > 1 and
            not renderer["fallbacks"] and not device.get("validation_errors"), "route_result")
    require(all(trace["checks"][backend + "_" + k] is True
                for k in ("replay", "window", "opened_replay", "device", "capture", "shaders")), "route_trace")
    traced = trace["runs"][backend]
    graphics = traced["result"]["renderer"]
    require(traced["code"] == 0 and graphics["backend"] == backend and
            all(graphics["device"].get(k) == device.get(k)
                for k in ("name", "api", "driver", "driver_info", "software", "device_type")),
            "traced_device_mismatch")
    software = (device.get("software") is True or device.get("device_type") == 4 or
                re.search("llvmpipe|lavapipe|swiftshader|warp|basic render", device["name"], re.I) is not None)
    hardware = (device.get("device_type") in (1, 2) if backend == "vulkan" else device.get("software") is False)
    kind = "software" if software else "hardware" if hardware else "unknown"
    matches = device["name"] in measured.get("graphics", [])
    return dict(backend=backend, status="local", kind=kind, api=api, device=device["name"],
                driver=device.get("driver_info") or device.get("driver"),
                frames=renderer["frames"], tick=run["tick"], adapter_name_observed=matches)


def editor_routes(extra, cell, graphics, machine):
    if extra is None or cell["platform"] not in extra["editors"]:
        for entry in graphics.values():
            entry["reason"] = "editor_backend_workflow_unverified"
        return
    item = extra["editors"][cell["platform"]]
    require(all(item[k] == cell[k] for k in ("artifact_id", "build_id", "manifest_digest")),
            "editor_package_mismatch")
    require(set(item["routes"]) <= graphics.keys(), "editor_unknown_backend")
    for backend in graphics:
        if backend not in item["routes"]:
            graphics[backend]["reason"] = "editor_backend_workflow_unverified"
            continue
        run = item["routes"][backend]
        require(run["backend"] == backend and run["passed"] is True and type(run["hardware"]) is bool and
                text_value(run["device"]), "editor_route")
        api = run["api"]
        require(api == "D3D12" if backend == "d3d12" else re.fullmatch(r"\d+\.\d+(?:\.\d+)?", api) and
                tuple(map(int, api.split(".")[:2])) >= (1, 3), "editor_api")
        software = re.search("llvmpipe|lavapipe|swiftshader|warp|basic render", run["device"], re.I)
        require(not (run["hardware"] and software), "editor_software_device")
        graphics[backend] = dict(backend=backend, status="local", api=api, device=run["device"],
                                 kind="hardware" if run["hardware"] else "software" if software else "unknown",
                                 scope="editor_playback", frames=run["frames"],
                                 driver=run["driver"], adapter_name_observed=run["device"] in machine.get("graphics", []))


def inspect_cell(root, summary, cell, machine, extra=None):
    product, platform = cell["product"], cell["platform"]
    system = platform.split("-")[0]
    short = "win" if system == "windows" else "linux"
    backends = BACKENDS[platform] if product in ("player", "editor") else ()
    capabilities = {k: "unverified" if k in CAPABILITIES[product] else "not_applicable"
                    for k in ("launch", "play", "connect", "edit", "develop")}
    graphics = {b: dict(backend=b, status="unverified") for b in backends}
    result = dict(product=product, platform=platform, artifact_id=cell.get("artifact_id"),
                  local_evidence=cell["machine"], issues=list(cell["issues"]), capabilities=capabilities,
                  graphics=graphics, independent_machine="unverified", blockers=list(machine["reasons"]))
    blockers = result["blockers"]
    blockers.append("clean_host_unverified")
    if machine["unknown_fields"]:
        blockers.append("inventory_incomplete")
    if product in ("player", "server"):
        blockers.append("independent_network_unverified")
    if product == "server":
        blockers.append("gpu_free_host_unverified")
    if product == "editor":
        blockers.append("interactive_editor_viewport_unverified")
    if product == "sdk":
        needed = ["cmake", "ninja", "cl" if system == "windows" else "clang++"]
        result["tool_versions_missing"] = [k for k in needed if k not in machine.get("tool_versions", {})]
        if result["tool_versions_missing"]:
            blockers.append("sdk_tool_inventory_incomplete")

    def read(name):
        return evidence._parse((root / name).read_bytes(), name)

    if cell["machine"] == "local":
        try:
            if product in ("player", "server"):
                trace = read(f"trace-{system}/report.json")
                require(trace["platform"].startswith(system.capitalize() + "-"), "trace_platform")
                if machine["status"] == "measured":
                    version = machine["os_version"] if system == "windows" else machine["kernel"]
                    result["os_version_observed"] = version in trace["platform"]
                    if not result["os_version_observed"]:
                        blockers.append("trace_os_differs_from_inventory")
                pairings = read("evidence/headless-cross.json")["passed"]
                result["connections"] = [dict(peer=p["server" if product == "player" else "player"],
                                              transport=p["transport"], tick=p["tick"])
                                         for p in pairings if p[product] == system]
                require(len(result["connections"]) == 2, "connection_count")
            if product == "player":
                route = read(f"route-{short}/report.json")
                require(set(route["required"]) == set(backends), "required_routes")
                markers = route["landmarks"]
                require([r["id"] for r in markers] ==
                        ["accepted", "fuse", "city", "tower_parking", "tower_entry", "completed", "harbor"] and
                        all(a["tick"] < b["tick"] for a, b in zip(markers, markers[1:])) and
                        markers[-1]["tick"] == 5207, "route_landmarks")
                for run in ("reference", "restored"):
                    state = read(f"host-{short}/{run}.json")["observation"]
                    require(state["stage"] == "completed" and state["returned"] is True and
                            state["rewards"] == 1, "mission_state")
                for b in backends:
                    graphics[b] = graphics_route(route, trace, b, summary["mission_digest"], machine)
                    entry = summary["routes"][f"{system}-{b}"]
                    require(all(entry[k] == graphics[b][k] for k in ("device", "tick", "frames")),
                            "summary_route_mismatch")
            elif product == "editor":
                lamp = read(f"lamp-{short}/report.json")
                require(summary["lamps"][system]["backend"] == lamp["backend"], "summary_lamp_mismatch")
                result["editing_backend"] = lamp["backend"]
                # A software lamp capture and a DXR query do not test an editor viewport.
                editor_routes(extra, cell, graphics, machine)
                if "editor_stream" in cell:
                    result["editor_stream"] = cell["editor_stream"]
                    capabilities["connect"] = "local"
                    blockers.append("independent_editor_stream_unverified")
            elif product == "sdk":
                sdk = read(f"sdk-{system}/report.json")
                require([c["argv"][1] for c in sdk["commands"]] ==
                        ["capabilities", "schema", "doctor", "build", "inspect", "run", "run", "inspect", "run"],
                        "sdk_operations")
            for key in CAPABILITIES[product]:
                capabilities[key] = "local"
        except (TypeError, KeyError, AttributeError, IndexError, ValueError, OSError, evidence.Issue) as exc:
            result["local_evidence"] = "mismatch"
            result["issues"].append(dict(code="mismatch", check=str(exc) if type(exc) is ValueError and
                                         re.fullmatch("[a-z_]+", str(exc)) else "workflow_data"))
            for b in backends:
                graphics[b] = dict(backend=b, status="unverified", reason="invalid_evidence")
    if result["local_evidence"] != "local":
        blockers.append("local_evidence_" + result["local_evidence"])
    for b, entry in graphics.items():
        if entry.get("kind") != "hardware":
            blockers.append(b + "_hardware_unverified")
        elif not entry["adapter_name_observed"]:
            blockers.append(b + "_adapter_not_in_inventory")
        if machine.get("loaders", {}).get(b) is not True:
            blockers.append(b + "_loader_unverified")
    return result


def reference_profiles(windows):
    # Compare model names only. Installed RAM, clocks, power, NVMe and sustained timing need separate evidence.
    results = {}
    for label, cpu, ram, gpu in (("G1", "Ryzen 5 5600", 32, "RTX 3060"),
                                 ("G2", "Ryzen 7 7700", 64, "RTX 4070"),
                                 ("S1", "Ryzen 5 5600", 32, None)):
        missing = ["reference_run_unverified", "power_and_storage_unverified"]
        if not re.search(r"\b" + cpu + r"\b", windows.get("cpu") or ""):
            missing.append("required_cpu_not_observed")
        if gpu and not any(re.search(r"\b" + gpu + r"$", name or "") for name in windows.get("graphics", [])):
            missing.append("required_gpu_not_observed")
        if not gpu:
            missing.append("graphics_services_disabled_unverified")
        results[label] = dict(required_cpu=cpu, required_ram_gib=ram, required_gpu=gpu,
                              status="unverified", reasons=missing)
    return results


def evaluate(source, manifest, pin, machines, editor_gpu=None, independent=None):
    with TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        index, summary, qa = copy_bundle(source, root, manifest, pin)
        extra = None
        if editor_gpu is not None:
            from scripts.m20_editor_lamp import verify
            folder, trusted = editor_gpu
            require(HEX.fullmatch(trusted.lower()), "editor_digest")
            extra = verify(Path(folder).resolve(), (source / "packages/index.json").resolve(), trusted.lower())
            require(extra["release_id"] == index["release_id"] and extra["index_sha256"] == qa["index_sha256"]
                    and extra["scope"] == "local_editor_playback_only"
                    and extra["clean_host_verified"] is False and extra["external_distribution"] is False
                    and isinstance(extra["editors"], dict) and extra["editors"]
                    and set(extra["editors"]) <= set(PLATFORMS), "editor_evidence_identity")
            for platform, row in extra["editors"].items():
                short = "win" if platform == "windows-x64" else "linux"
                require(row["inputs"]["report.json"] == summary["evidence_sha256"][f"lamp-{short}/report.json"],
                        "editor_lamp_report_mismatch")
        inventories = {p: inventory(p, machines.get(p), index["release_id"], qa["index_sha256"])
                       for p in PLATFORMS}
        items = [inspect_cell(root, summary, cell, inventories[cell["platform"]], extra) for cell in qa["items"]]
        local = sum(c["local_evidence"] == "local" for c in items)
        graphical = [g for c in items for g in c["graphics"].values()]
        streams = qa.get("editor_streams_required", False)
        required = evidence._reports() | (STREAM_REPORTS if streams else set())
        all_required = set(summary["evidence_sha256"]) == required
        gaps = []
        blockers = ["independent_machine_evidence_missing", "distribution_approval_unverified",
                    "signing_unverified"]
        if not (qa["complete"] and all_required):
            blockers.append("local_evidence_incomplete")
        for platform, info in inventories.items():
            if info["status"] != "measured":
                blockers.append(f"inventory_{info['status']}:{platform}")
        for item in items:
            key = item["platform"] + "/" + item["product"]
            if item["local_evidence"] != "local":
                blockers.append(f"local_workflow_unverified:{key}")
            for backend, route in item["graphics"].items():
                if route.get("kind") == "hardware":
                    continue
                reason = route.get("reason", "software_renderer" if route.get("kind") == "software"
                                   else "hardware_unverified")
                blockers.append(f"hardware_graphics_unverified:{key}/{backend}")
                gaps.append(dict(platform=item["platform"], product=item["product"], backend=backend,
                                 reason=reason, observed_device=route.get("device")))
        report = dict(schema="b3d.readiness.1", release_id=index["release_id"], index_sha256=qa["index_sha256"],
                    manifest_sha256=pin.lower(), scope="local", clean_host_verified=False,
                    editor_gpu_sha256=editor_gpu[1].lower() if extra else None,
                    stable=False, external_distribution=False, issues=qa["issues"],
                    checks=dict(local_cells=local, required_cells=len(items),
                                pinned_evidence_complete=all_required and qa["complete"],
                                local_workflows_complete=local == len(items) and qa["complete"] and all_required,
                                inventory_valid=all(d["status"] == "measured" for d in inventories.values()),
                                hardware_graphics_observed=sum(g.get("kind") == "hardware" for g in graphical),
                                required_graphics=len(graphical),
                                independent_cells=sum(c["independent_machine"] == "verified" for c in items)),
                    blockers=blockers, hardware_graphics_gaps=gaps, inventories=inventories, items=items,
                    reference_profiles=reference_profiles(inventories["windows-x64"]))
        if streams:
            for item in items:
                if item["product"] == "editor" and "editor_stream" not in item:
                    item["capabilities"]["connect"] = "unverified"
                    item["blockers"].append("editor_stream_unverified")
            ok = sum("editor_stream" in item and item["local_evidence"] == "local" for item in items)
            report["checks"].update(editor_streams_observed=ok, required_editor_streams=2,
                                    required_evidence_reports=len(required))
            report["blockers"].append("independent_editor_stream_unverified")
        if independent is not None:
            from scripts.m20_independent import attach
            attach(report, root, machines, independent)
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="QA root containing packages/index.json")
    parser.add_argument("--manifest", type=Path, required=True, help="Pinned local delivery QA summary")
    parser.add_argument("--manifest-sha256", required=True)
    for platform in PLATFORMS:
        parser.add_argument("--" + platform, nargs=2, metavar=("INVENTORY", "SHA256"))
    parser.add_argument("--editor-gpu", nargs=2, metavar=("DIRECTORY", "SHA256"),
                        help="Optional pinned dual-version editor viewport evidence")
    parser.add_argument("--independent", nargs=3, metavar=("STORE", "POLICY", "SHA256"),
                        help="Recheck imported field sessions against a separately pinned controller policy")
    parser.add_argument("--output", type=Path, help="New file. Defaults to stdout.")
    parser.add_argument("--require-independent", action="store_true",
                        help="Require clean machines, independent network, interactive editor and applicable streams")
    args = parser.parse_args()
    machines = {}
    for platform in PLATFORMS:
        flag = getattr(args, platform.replace("-", "_"))
        if flag:
            machines[platform] = Path(flag[0]), flag[1]
    try:
        result = evaluate(args.source, args.manifest, args.manifest_sha256, machines, args.editor_gpu, args.independent)
        checks = result["checks"]
        rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf8", newline="\n") as f:
                f.write(rendered)
            print(json.dumps(checks))
        else:
            print(rendered, end="")
        if (not checks["local_workflows_complete"] or not checks["inventory_valid"]
                or checks.get("independent_invalid")):
            return 1
        return int(args.require_independent and checks.get("independent_requirements_complete") is not True)
    except (B3DError, ImportError, KeyError, IndexError, OSError, AttributeError, TypeError, ValueError,
            evidence.Issue, sqlite3.Error) as exc:
        error = exc.row if isinstance(exc, evidence.Issue) else str(exc)
        print(json.dumps(dict(error=type(exc).__name__, detail=error)), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
