"""Recheck M20 field receipts from raw files. Never sign or change a release channel."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
from types import ModuleType


HERE = Path(__file__).resolve()
ROOT = HERE.parents[1]
HEX = re.compile("[a-f0-9]{64}")
SOFTWARE = re.compile(r"llvmpipe|lavapipe|swiftshader|warp|basic render|software|unknown|\bcpu\b", re.I)
GRAPHICS = {"windows-x64": {"d3d12", "vulkan"}, "linux-x64": {"vulkan"}}
CELLS = sorted((platform, product) for platform in GRAPHICS for product in ("editor", "player", "sdk", "server"))
CONTROL = {"policy", "policy_sha256", "store"}
REQUIRED = {"source", "manifest", "manifest_sha256", "inventories"}
LIMIT = 16 * 1024**2


def require(condition, code):
    if not condition:
        raise ValueError("qualification_" + code)


def _parse(raw):
    def unique(pairs):
        result = dict(pairs)
        require(len(pairs) == len(result), "duplicate")
        return result

    require(len(raw) <= LIMIT, "size")
    value = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(value, dict), "object")
    return value


def _pin(value):
    require(isinstance(value, str) and HEX.fullmatch(value), "digest")
    return value


def _path(value, directory=False):
    require(isinstance(value, str) and not value.replace("\\", "/").startswith("//"), "path")
    path = Path(value)
    require(path.is_absolute() and ".." not in path.parts and path.resolve(strict=True) == path, "path")
    require(path.is_dir() if directory else path.is_file(), "file_type")
    return path


def _pinned(row, directory=False):
    require(isinstance(row, dict) and set(row) == {"path", "sha256"}, "pinned_file")
    return _path(row["path"], directory), _pin(row["sha256"])


def _inputs(data):
    require(isinstance(data, dict) and REQUIRED <= set(data) <= REQUIRED | CONTROL | {"editor_gpu"}, "inputs")
    require(isinstance(data["inventories"], dict) and set(data["inventories"]) == set(GRAPHICS), "platforms")
    ledger = None
    if CONTROL.intersection(data):
        require(CONTROL <= set(data), "controller")
        ledger = (_path(data["store"], True), _path(data["policy"]), _pin(data["policy_sha256"]))
    return dict(source=_path(data["source"], True), manifest=_path(data["manifest"]),
                pin=_pin(data["manifest_sha256"]), independent=ledger,
                machines={k: _pinned(v) for k, v in data["inventories"].items()},
                editor_gpu=_pinned(data["editor_gpu"], True) if "editor_gpu" in data else None)


def _receipt(item, artifact, seen):
    # Count only the independently captured routes, never the combined local + field total.
    platform, product = item["platform"], item["product"]
    result = dict(platform=platform, product=product, artifact_id=artifact, verified=False, routes={},
                  challenge=None, proof=None, run_sha256=None, review_sha256=None)
    if item["independent_machine"] != "verified":
        return result
    receipt = item["independent_receipt"]
    require(item["artifact_id"] == artifact and all(receipt[k] == result[k]
            for k in ("platform", "product", "artifact_id")) and item["local_evidence"] == "local"
            and not item["independent_issues"], "receipt_binding")
    for key in ("challenge", "proof", "run_sha256", "review_sha256"):
        value = _pin(receipt[key])
        require((key, value) not in seen, "receipt_replay")
        seen.add((key, value))
        result[key] = value
    expected = GRAPHICS[platform] if product in ("editor", "player") else set()
    routes = receipt["routes"]
    require(isinstance(routes, dict) and set(routes) == expected, "field_routes")
    for name, route in routes.items():
        require(route["hardware"] is True and route["device"].strip()
                and not SOFTWARE.search(route["device"]), "software_route")
        api = route["api"]
        require(api == "D3D12" if name == "d3d12" else re.fullmatch(r"\d+\.\d+(?:\.\d+)?", api)
                and tuple(map(int, api.split(".")[:2])) >= (1, 3), "api")
        result["routes"][name] = dict(hardware=True, device=route["device"], api=api)
    result["verified"] = True
    return result


def _summarize(index, options, report):
    from b3d import m20
    from scripts import m20_independent as field
    pin = options["independent"][2] if options["independent"] else None
    require(report["index_sha256"] == m20.digest(index) and report["release_id"] == index["release_id"]
            and report["manifest_sha256"] == options["pin"] and report.get("field_policy_sha256") == pin,
            "report_binding")
    checks = report["checks"]
    # The transaction layer independently verifies these two approvals. All other
    # unresolved readiness requirements, including future additions, fail closed.
    blockers = set(report["blockers"]) - field.TRANSACTION_CHECKS
    if checks.get("independent_requirements_complete") is not True:
        blockers.add("field_scope_incomplete")
    if not pin:
        blockers.add("field_controller_missing")
    if (checks["local_workflows_complete"] is not True or checks["pinned_evidence_complete"] is not True
            or checks["inventory_valid"] is not True or checks["local_cells"] != 8 or checks["required_cells"] != 8
            or report["issues"]):
        blockers.add("local_evidence_incomplete")
    items = sorted(report["items"], key=lambda row: (row["platform"], row["product"]))
    require([(row["platform"], row["product"]) for row in items] == CELLS, "matrix")
    artifacts = {(p["platform"], p["product"]): _pin(p["artifact_id"]) for p in index["packages"]}
    require(sorted(artifacts) == CELLS and len(index["packages"]) == 8, "products")
    seen, receipts = set(), []
    for item, key in zip(items, CELLS):
        receipt = _receipt(item, artifacts[key], seen)
        receipts.append(receipt)
        if not receipt["verified"]:
            reason = "field_invalid" if item.get("independent_issues") not in (None, [], ["field_run_missing"]) else "field_missing"
            blockers.add(f"{reason}:{key[0]}/{key[1]}")
        else:
            blockers.update(item["blockers"])
    blockers.update(field.required_gaps(report))
    if (checks.get("independent_invalid", 0) or report["clean_host_verified"] is not True
            or checks["independent_cells"] != 8):
        blockers.add("field_incomplete")
    if sum(len(r["routes"]) for r in receipts) != 6:
        blockers.add("field_hardware_incomplete")
    return dict(schema="b3d.qualification.1", release_id=index["release_id"], index_sha256=report["index_sha256"],
                policy_sha256=pin, manifest_sha256=options["pin"], readiness_sha256=m20.digest(report),
                qualified=not blockers, blockers=sorted(blockers), receipts=receipts)


def _worker(index, inputs):
    # The controller starts this process in isolated mode. Bind the helper package
    # before importing any verifier, including lazy imports in m20_independent.
    require(sys.flags.isolated and "scripts" not in sys.modules and "b3d" not in sys.modules, "isolation")
    sys.path.insert(0, str(ROOT))
    helpers = ModuleType("scripts")
    helpers.__path__ = [str(HERE.parent)]
    sys.modules["scripts"] = helpers
    from b3d import m20
    from scripts import m20_independent, m20_readiness
    options = _inputs(inputs)
    expected = m20_independent.read_index(options["source"]/"packages/index.json", m20.digest(index))
    require(index == expected, "index")
    report = m20_readiness.evaluate(**options)
    return _summarize(index, options, report)


def verify(index, inputs):
    """Verify original evidence, never a qualification JSON. Structural failures raise ValueError."""
    try:
        body = json.dumps(dict(index=index, inputs=inputs), allow_nan=False, ensure_ascii=False).encode()
        require(len(body) <= LIMIT, "size")
        job = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(HERE), "--stdin"],
                             cwd=ROOT, input=body, capture_output=True, timeout=900, check=False)
        if job.returncode:
            detail = job.stderr.decode(errors="replace").strip()
            if re.fullmatch("qualification_[a-z_]+", detail):
                raise ValueError(detail)
            raise ValueError("qualification_invalid")
        result = _parse(job.stdout)
        require(result["schema"] == "b3d.qualification.1" and type(result["qualified"]) is bool, "result")
        return result
    except (OSError, subprocess.SubprocessError, TypeError, KeyError, RecursionError) as exc:
        raise ValueError("qualification_failed") from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, help="Original index.json")
    parser.add_argument("--index-sha256", help="Independently pinned SHA-256 of index.json")
    parser.add_argument("--inputs", type=Path, help="Controller input descriptor, never a readiness summary")
    parser.add_argument("--stdin", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if args.stdin:
            request = _parse(sys.stdin.buffer.read(LIMIT + 1))
            result = _worker(request["index"], request["inputs"])
        else:
            from hashlib import sha256
            require(args.index and args.inputs and args.index_sha256, "arguments")
            with args.index.open("rb") as f:
                raw = f.read(LIMIT + 1)
            require(sha256(raw).hexdigest() == _pin(args.index_sha256), "index_digest")
            with args.inputs.open("rb") as f:
                result = verify(_parse(raw), _parse(f.read(LIMIT + 1)))
        print(json.dumps(result, sort_keys=True, allow_nan=False, indent=2))
        return 0 if args.stdin or result["qualified"] else 1
    except Exception as exc:
        detail = str(exc)
        print(detail if re.fullmatch("qualification_[a-z_]+", detail) else "qualification_invalid", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
