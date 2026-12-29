"""核對本機 M20 候選所附證據。只接受固定相對路徑，不執行報告中的命令。"""
import hashlib
import json
from pathlib import Path
import re
import stat

from . import B3DError
from .m20 import MATRIX, archive, checked, digest


class Issue(Exception):
    def __init__(self, code, file, check, **fields):
        self.row = dict(code=code, file=file, check=check, **fields)


def require(ok, file, check):
    if not ok:
        raise Issue("mismatch", file, check)


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Repeated JSON key")
    return obj


def _parse(raw, name):
    try:
        obj = json.loads(raw, object_pairs_hook=_unique)
        require(isinstance(obj, dict), name, "object")
        return obj
    except (ValueError, RecursionError):
        raise Issue("mismatch", name, "json") from None


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _reports(editor_streams=False):
    names = {"packages/index.json", "archive-check/archive-report.json", "evidence/headless-cross.json",
             "door-cross/report.json", "dxr-report.json", "cross-builtin/report.json",
             "cross-edited/report.json", "channels.json"}
    for system, short in [("windows", "win"), ("linux", "linux")]:
        if editor_streams:
            names.add(f"evidence/editor-stream-{system}.json")
        names.update({f"evidence/headless-{system}.json", f"trace-{system}/report.json",
                      f"sdk-{system}/report.json", f"lamp-{short}/report.json", f"route-{short}/report.json",
                      f"host-{short}/report.json", f"host-server-{short}/report.json", f"bake-{short}.json",
                      f"fault-{short}.json", f"fault-{short}-basic.json",
                      f"install-previous-player-{short}.json", f"install-player-{short}.json",
                      f"install-editor-{short}.json", f"host-negative/test-{short}-index/evidence/report.json",
                      f"host-negative/test-{short}-archive/evidence/report.json"})
    return names


def _sum_list(data, name):
    results = {}
    try:
        for line in data.decode("ascii").splitlines():
            row = re.fullmatch(r"([0-9a-f]{64})  ([a-z0-9][a-z0-9.-]{0,80})", line)
            require(row and row[2] not in results, name, "checksum_format")
            results[row[2]] = row[1]
    except UnicodeError:
        raise Issue("mismatch", name, "checksum_format") from None
    return results


def _host_files():
    names = {"binaries.txt", "commands.txt", "index.json", "os.txt", "player-manifest.json", "report.json",
             "progress.save", "progress.save.lock", "route.jsonl", "server-manifest.json", "server-modules.txt"}
    for action in ("inspect","join","mismatch","start","step","stop"):
        names.add(action+".request")
    for backend in ("vulkan","d3d12"):
        names.update(backend+ext for ext in (".bmp",".bmp.lock",".save",".save.lock"))
    for action in ("inspect","join","mismatch","start","step","stop","reference","restored","partial",
                   "capabilities","vulkan","vulkan-restore","d3d12","d3d12-restore"):
        names.update((action+".json", action+".stderr"))
    return names


class Bundle:
    def __init__(self, folder, index):
        self.root = Path(folder).absolute()
        if str(self.root).startswith(("\\\\", "//")) or ".." in self.root.parts:
            raise B3DError("PERMISSION_DENIED", "請使用本機證據目錄。")
        self.index = index
        self.hashes = {}
        self.reports = {}
        self.errors = {}
        self.expected = {}
        self.index_sha = digest(index)
        self.rid = checked(index["release_id"])

    def path(self, name):
        # Callers supply fixed names only. Check each ancestor before opening a child.
        try:
            p = self.root
            if p.resolve() != p:
                raise Issue("mismatch", name, "linked_directory")
            archive._reject_link(p)
            for part in name.split("/"):
                p = p/part
                archive._reject_link(p)
            if not stat.S_ISREG(p.lstat().st_mode):
                raise Issue("mismatch", name, "regular_file")
            return p
        except FileNotFoundError:
            raise Issue("missing", name, "file") from None
        except (ValueError, RuntimeError, OSError):
            raise Issue("mismatch", name, "path") from None

    def data(self, name, expected=None):
        p = self.path(name)
        with p.open("rb") as stream:
            data = stream.read(16*1024**2+1)
        require(len(data) <= 16*1024**2, name, "size_limit")
        self.hashes[name] = actual = _sha(data)
        if expected is not None and expected != actual:
            raise Issue("mismatch", name, "sha256", expected=expected, actual=actual)
        return data

    def read(self, name):
        if name in self.errors:
            raise self.errors[name]
        if name not in self.reports:
            raise Issue("missing", name, "evidence_sha256")
        return self.reports[name]

    def load(self, pin):
        name = "checked.json"
        self.manifest = _parse(self.data(name, pin), name)
        require(self.manifest.get("release_id") == self.rid and
                self.manifest.get("external_distribution") is False, name, "release_id")
        self.expected = self.manifest.get("evidence_sha256")
        require(isinstance(self.expected, dict) and set(self.expected) <= _reports(True), name, "evidence_names")
        require(isinstance(self.manifest.get("artifacts"), dict), name, "artifacts")
        require(set(self.manifest["artifacts"]) <= {p["filename"] for p in self.index["packages"]},
                name, "unknown_artifact")
        for key, expected in self.expected.items():
            try:
                require(isinstance(expected, str) and re.fullmatch("[0-9a-f]{64}", expected), key, "sha256_format")
                self.reports[key] = _parse(self.data(key, expected), key)
            except Issue as e:
                self.errors[key] = e
            except OSError:
                self.errors[key] = Issue("mismatch", key, "read")
        key = "packages/index.json"
        require(self.read(key) == self.index and self.hashes[key] == self.index_sha and
                self.index.get("external_distribution") is False and
                digest({k: v for k, v in self.index.items() if k != "release_id"}) == self.rid, key, "index")

    def inventory(self, cell, record):
        product, platform = cell["product"], cell["platform"]
        ext = ".zip" if platform == "windows-x64" else ".tar.gz"
        filename = f"b3d-{product}-{platform}{ext}"
        require(record["filename"] == filename and self.manifest["artifacts"].get(filename) ==
                record["artifact_id"], "checked.json", "artifact_id")
        name = "packages/" + filename
        path = self.path(name)
        require(path.stat().st_size == record["size"], name, "size")
        try:
            manifest = archive.verify(path, record)
        except (ValueError, OSError, RecursionError):
            raise Issue("mismatch", name, "archive_integrity") from None
        require(manifest["plan_id"] == self.index["plan_id"] and manifest["worlds"] == self.index["worlds"],
                name, "plan_or_worlds")
        cell.update(artifact_id=record["artifact_id"], build_id=record["build_id"],
                    manifest_digest=record["manifest_digest"])
        self.hashes[name] = record["artifact_id"]
        files = {f["path"]: f["sha256"] for f in manifest["files"]}
        for path in ("b3d-" + product, "b3d-install"):
            require(path + cell["suffix"] in files, name, "entry")
        cell["bindings"] = {k: v for k, v in files.items()
                            if k.startswith(("b3d-", "shaders/", ".runtime/game/build/b3d-"))
                            or k == "game/editor/street_lamp.gltf"}
        return files

    def rebuild(self, record):
        name = "archive-check/archive-report.json"
        audit = self.read(name)
        entries = [row for row in audit["packages"] if row["filename"] == record["filename"]]
        require(audit["release_id"] == self.rid and len(entries) == 1, name, "rebuild_release")
        entry = entries[0]
        require(entry["input"] == record and entry["differences"] == [] and entry["against_original"] == [[], []]
                and len(entry["rebuilds"]) == 2 and all(
                    x["artifact_id"] == record["artifact_id"] and x["manifest_digest"] == record["manifest_digest"]
                    for x in entry["rebuilds"]), name, "repack")
        for case in ("missing_license", "modified_member"):
            fault = entry["faults"][case]
            require(fault["inner"] and fault["outer"] and fault["artifact_id"] != record["artifact_id"],
                    name, case)

    def sdk(self, record, files, system, suffix):
        name = f"sdk-{system}/report.json"
        report = self.read(name)
        require(report["release_id"] == self.rid and report["package"] == record and
                report["sdk_sha256"] == files["b3d-sdk"+suffix], name, "sdk_identity")
        require(report["case"] == "M20-A03" and report["passed"] is True and len(report["modules"]) == 2
                and [c["exit"] for c in report["commands"]] == [0,0,0,0,0,0,1,1,0], name, "sdk_consumer")

    def lamp(self, record, files, short, suffix):
        name = f"lamp-{short}/report.json"
        report = self.read(name)
        require(report["platform"] == record["platform"] and report["build_id"] == record["build_id"] and
                report["manifest_sha256"] == record["manifest_digest"] and
                report["host"] == files[".runtime/game/build/b3d-game.exe"] and
                report["player"] == files[".runtime/game/build/b3d-island"+suffix] and
                report["source"] == files["game/editor/street_lamp.gltf"], name, "editor_identity")
        require(report["passed"] is True and report["bundled"] is True and report["legacy"] is False and
                report["source_unchanged"] is True and report["photometry_verified"] is True and
                report["missing_blender"] == "MISSING_DEPENDENCY", name, "editor_workflow")
        a, b = report["versions"]
        require(all(a[k] != b[k] for k in ("revision", "manifest", "position", "capture_sha256")), name, "edit")
        for phase, row in zip(("before", "after"), (a,b)):
            self.data(f"lamp-{short}/{phase}.bmp", row["capture_sha256"])

    def editor_stream(self, editor, dedicated):
        platform = editor["platform"]
        system = platform.split("-")[0]
        name = f"evidence/editor-stream-{system}.json"
        report = self.read(name)
        server = "b3d-server" + (".exe" if system == "windows" else "")
        binaries = editor.get("bindings", {})
        host = binaries.get(".runtime/game/build/b3d-game.exe")
        sidecar = binaries.get(".runtime/game/build/" + server)
        present = {p for p in ("b3d-server", "b3d-server.exe") if ".runtime/game/build/" + p in binaries}
        require(present == {server} and host and sidecar and sidecar == dedicated.get("bindings", {}).get(server)
                and report["host_sha256"] == host and report["server_sha256"] == sidecar,
                name, "editor_server_binding")
        handshake = self.index["compatibility"]["network"]
        require(set(handshake) == {"network_version", "physics_profile", "schema_digest", "action_digest",
                                   "simulation_digest", "tick_rate"} and report["handshake"] == handshake
                and report["shutdown"] is True, name, "editor_authority")
        peers = report["subscriptions"]
        require(isinstance(peers, dict) and set(peers) == {"player", "spectator"}, name, "editor_roles")
        for row in peers.values():
            require(row["ticks"] == [1, 2, 3] and row["applied_tick"] == row["view_tick"] == 3
                    and all(type(n) is int for n in [*row["ticks"], row["applied_tick"], row["view_tick"]]),
                    name, "editor_ticks")
            require(re.fullmatch("[a-f0-9]{64}", row["applied_digest"])
                    and row["applied_digest"] == row["visible_digest"] == row["server_digest"],
                    name, "editor_replica")
        fields = ("ticks", "applied_tick", "view_tick", "applied_digest", "visible_digest", "server_digest")
        editor["editor_stream"] = dict(report_sha256=self.hashes[name], scope="local_editor_loopback",
                                       server_artifact_id=dedicated["artifact_id"], host_sha256=host,
                                       server_sha256=sidecar, handshake=handshake, shutdown=True,
                                       subscriptions={role:{k: row[k] for k in fields} for role, row in peers.items()})

    def check_streams(self, result):
        # 舊封裝不附專服。任一端附帶專服時，兩端都必須提供同版串流實測。
        items = {(c["product"], c["platform"]): c for c in result["items"]}
        sides = {".runtime/game/build/b3d-server", ".runtime/game/build/b3d-server.exe"}
        embedded = any(sides.intersection(c.get("bindings", {}))
                       for c in result["items"] if c["product"] == "editor")
        if not embedded and not (_reports(True) - _reports()).intersection(self.expected):
            return
        result["editor_streams_required"] = True
        for name in sorted(_reports() - self.expected.keys()):
            result["issues"].append(dict(code="missing", file=name, check="evidence_sha256"))
        for platform in ("windows-x64", "linux-x64"):
            editor = items["editor", platform]
            _attempt(editor, self.editor_stream, editor, items["server", platform])

    def trace(self, record, files, system, suffix):
        name = f"trace-{system}/report.json"
        report = self.read(name)
        product = record["product"]
        info = report[product]
        require(report["release_id"] == self.rid and info["build_id"] == record["build_id"] and
                info["manifest_digest"] == record["manifest_digest"] and info["sha256"] ==
                files["b3d-"+product+suffix] and info["shaders"] == {
                    f: h for f,h in files.items() if f.startswith("shaders/")}, name, "trace_identity")
        checks = report["checks"]
        require(report["passed"] is True and all(checks[k] is True for k in (
            "saved", "completed", "opened_save", "authority_lock", "two_worlds", "server_media_modules_absent",
            "server_media_devices_absent", "server_media_calls_absent", "no_creator_runtime"))
            and all(v is True for v in checks.values()), name, "trace_checks")

    def headless(self, record, files, system, suffix):
        product = record["product"]
        role = "server" if product == "server" else "client"
        binary = files["b3d-" + role + suffix]
        name = f"evidence/headless-{system}.json"
        report = self.read(name)
        network = self.index["compatibility"]["network"]
        require(network and report["handshake"] == network and report[role+"_sha256"] == binary and
                report["mismatch"] == "REVISION_CONFLICT" and report["quest"] == "accepted" and
                [c["instance_id"] for c in report["cities"]] == ["coast-a", "coast-b"], name, "headless")
        name = "evidence/headless-cross.json"
        cross = self.read(name)
        pairings = {(r["player"],r["server"]) for r in cross["passed"] if r["tick"] > 0}
        require(cross["artifacts"][system+"-"+product]["sha256"] == binary and cross["handshake"] == network
                and pairings == {(a,b) for a in ("windows","linux") for b in ("windows","linux")},
                name, "cross_platform")

    def host(self, record, files, short, suffix):
        role = record["product"]
        both = role == "player"
        folder = f"host-{short}" if both else f"host-server-{short}"
        name = folder+"/report.json"
        report = self.read(name)
        require(report["schema"] == "b3d.host.1" and report["passed"] is True and report["stage"] == "done"
                and report["platform"] == record["platform"] and report["release_id"] == self.rid and
                report["index_sha256"] == self.index_sha and report["server_ticks"] == [12,0] and
                report["mode"] == ("both" if both else "server") and report["graphics"] is both and
                report["mission_digest"] == (self.manifest["mission_digest"] if both else ""), name, "host")
        name = folder+"/SHA256SUMS"
        sums = _sum_list(self.data(name), name)
        required = {"binaries.txt","index.json","report.json","inspect.json","mismatch.json","server-manifest.json"}
        if both:
            required.update(("player-manifest.json", "reference.json", "restored.json"))
        require(required <= sums.keys() <= _host_files(), name, "host_inventory")
        evidence = {}
        for leaf, expected in sums.items():
            archive._validate_name(leaf)
            raw = self.data(folder+"/"+leaf, expected)
            if leaf in required and not leaf.endswith("manifest.json"):
                evidence[leaf] = raw
        require(sums["index.json"] == self.index_sha and sums["report.json"] == self.expected[folder+"/report.json"]
                and sums[role+"-manifest.json"] == record["manifest_digest"], name, "host_bindings")
        binaries = _sum_list(evidence["binaries.txt"], folder+"/binaries.txt")
        for key in (["b3d-player","b3d-client"] if both else ["b3d-server"]):
            require(binaries.get(key+suffix) == files[key+suffix], folder+"/binaries.txt", "host_binary")
        inspection = _parse(evidence["inspect.json"], name)["result"]["items"]
        require(_parse(evidence["mismatch.json"], name)["error"]["code"] == "REVISION_CONFLICT" and
                [(r["instance_id"], r["tick"]) for r in inspection] == [("island",12),("control",0)] and
                all(r["handshake"] == self.index["compatibility"]["network"] for r in inspection),
                name, "host_authority")
        if both:
            for f in ("reference.json", "restored.json"):
                require(_parse(evidence[f], name)["digest"] == report["mission_digest"], folder+"/"+f, "mission")

    def route(self, record, files, short, suffix):
        name = f"route-{short}/report.json"
        report = self.read(name)
        require(report["release_id"] == self.rid and report["artifact_id"] == record["artifact_id"] and
                report["executable"] == files["b3d-player"+suffix] and report["passed"] is True and
                report["platform"] == record["platform"], name, "route")
        runs = report["runs"]
        mission = self.manifest["mission_digest"]
        require(runs["reference"]["digest"] == mission and runs["reference"]["tick"] == 5207, name, "mission")
        for backend in (["vulkan", "d3d12"] if suffix else ["vulkan"]):
            run = runs[backend]
            gfx = run["renderer"]
            require(run["digest"] == runs[backend+"-restore"]["digest"] == mission and
                    gfx["backend"] == backend and not gfx["fallbacks"] and gfx["frames"] > 1 and
                    gfx["capture"]["hud"] is True, name, "backend")
            self.data(f"route-{short}/{backend}.bmp", gfx["capture"]["sha256"])


def _attempt(cell, check, *args):
    try:
        return check(*args)
    except Issue as exc:
        cell["issues"].append(exc.row)
    except (OSError, KeyError, ValueError, IndexError, TypeError, AttributeError, RecursionError):
        cell["issues"].append(dict(code="mismatch", file=check.__name__, check="format_or_io"))
    return None


def verify(evidence_dir, index, evidence_manifest_sha256=None):
    """核對指定目錄。此函式不寫入驗證庫、不採信報告宣稱的簽章或機器身分。"""
    bundle = Bundle(evidence_dir, index)
    result = dict(release_id=bundle.rid, index_sha256=bundle.index_sha, manifest_sha256=None,
                  evidence_sha256=bundle.hashes, scope="local", clean_host_verified=False, stable=False,
                  issues=[], items=[])
    pin = checked(evidence_manifest_sha256) if evidence_manifest_sha256 is not None else None
    _attempt(result, bundle.load, pin)
    result["manifest_sha256"] = bundle.hashes.get("checked.json")
    result["pinned"] = pin is not None and pin == result["manifest_sha256"]
    for product, platform in MATRIX:
        suffix = ".exe" if platform == "windows-x64" else ""
        system = platform.split("-")[0]
        short = "win" if suffix else "linux"
        cell = dict(product=product, platform=platform, suffix=suffix, issues=list(result["issues"]))
        result["items"].append(cell)
        records = [r for r in index["packages"] if (r["product"],r["platform"]) == (product,platform)]
        if len(records) != 1:
            cell["issues"].append(dict(file="packages/index.json", check="package",
                                       code="missing" if not records else "mismatch"))
        if not cell["issues"]:
            record = records[0]
            files = _attempt(cell, bundle.inventory, cell, record)
            _attempt(cell, bundle.rebuild, record)
            if files and product in ("player","server"):
                _attempt(cell, bundle.host, record, files, short, suffix)
                _attempt(cell, bundle.trace, record, files, system, suffix)
                _attempt(cell, bundle.headless, record, files, system, suffix)
                if product == "player":
                    _attempt(cell, bundle.route, record, files, short, suffix)
            if files and product == "sdk":
                _attempt(cell, bundle.sdk, record, files, system, suffix)
            if files and product == "editor":
                _attempt(cell, bundle.lamp, record, files, short, suffix)
        cell.pop("suffix")
    if isinstance(bundle.expected, dict):
        bundle.check_streams(result)
    for cell in result["items"]:
        codes = {issue["code"] for issue in cell["issues"]}
        cell["machine"] = "mismatch" if "mismatch" in codes else "missing" if codes else "local"
    result["issues"].extend(e.row for e in bundle.errors.values() if e.row not in result["issues"])
    result["complete"] = not result["issues"] and all(i["machine"] == "local" for i in result["items"])
    return result


def attach(report, evidence_dir, index, pin):
    """保留原有封裝判決，明確要求的證據不完整時另行阻擋預覽。"""
    evidence = verify(evidence_dir, index, pin)
    report["evidence"] = evidence
    cells = {(c["product"], c["platform"]): c for c in evidence["items"]}
    for item in report["items"]:
        cell = cells[item["product"], item["platform"]]
        item["machine"] = cell["machine"]
        item["issues"] = cell["issues"]
        if item["machine"] != "local" and item["archive"] != "failed":
            report["failures"].append(item)
    if not evidence["complete"]:
        report["preview"] = False
        report["blockers"].append("local_evidence_incomplete")
