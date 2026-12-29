"""本機發行記錄。只有封裝後的內容可進入通道。"""
from contextlib import closing
from datetime import datetime, timezone
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import B3DError, game, m20_archive as archive, store
from .game_commands_m20 import PLATFORMS, PRODUCTS

PROJECT = Path(__file__).resolve().parents[1]
MATRIX = [(product, platform) for platform in PLATFORMS for product in PRODUCTS]


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else encode(value)).hexdigest()


def checked(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise B3DError("INVALID_ARGUMENT", "需要完整的 SHA-256 摘要。")
    return value


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_lock(path, key, expected, targets):
    if not path.is_file():
        raise B3DError("NOT_FOUND", "查無指定紀錄。")
    data = json.loads(path.read_bytes())
    if data.pop(key) != expected or digest(data) != expected:
        raise B3DError("EXECUTION_FAILED", "索引或計畫的摘要不符。")
    if targets != data["targets"]:
        raise B3DError("INVALID_ARGUMENT", "世界集合與發行組不同。")
    return {key: expected, **data}


def player_backends(folder, platform):
    marker = folder/"b3d-player-backends.txt"
    if not marker.exists():
        return ("software",)  # Legacy player builds predate GPU support.
    archive._reject_link(marker)
    names = tuple(marker.read_text("ascii").splitlines())
    allowed = {"software", "vulkan"}
    if platform == "windows-x64":
        allowed.add("d3d12")
    if not names or len(names) != len(set(names)) or not set(names) <= allowed:
        raise B3DError("INVALID_ARGUMENT", "玩家繪圖後端與目標平台不符。", {"backends": names})
    return names


def player_shaders(backends):
    for backend, ext in (("vulkan", "spv"), ("d3d12", "dxil")):
        if backend in backends:
            for stage in ("vs", "ps"):
                yield f"shaders/{stage}.{ext}"


def inputs(folder, product, platform):
    suffix = ".exe" if platform == "windows-x64" else ""
    entries = {"b3d-install"+suffix: folder/("b3d-install"+suffix)}
    main = "b3d-"+product+suffix
    if product in ("sdk", "editor"):
        source = folder/(product+"-dist")
        if source.exists():
            for name, (path, _, _) in archive._collect(source, product, {"python_editor": True}).items():
                if name in entries:
                    raise ValueError(f"保留的安裝工具名稱 {name}")
                if product == "editor" and name.startswith(("b3d/game_commands_m20", "b3d/m20")):
                    continue
                entries[name] = path
        entries[main] = source/main
        if product == "sdk":
            for item in ("example/CMakeLists.txt", "include/abi.hpp", "include/host.hpp",
                         "lib/b3d_sdk.lib" if suffix else "lib/libb3d_sdk.a"):
                entries[item] = source/item
    else:
        entries[main] = folder/(("b3d-island" if product == "player" else "b3d-server")+suffix)
        if product == "player":
            entries["b3d-client"+suffix] = folder/("b3d-client"+suffix)
            backends = player_backends(folder, platform)
            if (folder/"b3d-player-backends.txt").exists():
                entries["b3d-player-backends.txt"] = folder/"b3d-player-backends.txt"
            for name in player_shaders(backends):
                entries[name] = folder/name
        if (folder/"handshake.json").is_file():
            entries["handshake.json"] = folder/"handshake.json"
    for name, path in entries.items():
        if path.exists():
            archive._reject_link(path)
            if name not in (main, "b3d-install"+suffix,"b3d-client"+suffix):
                continue
            with path.open("rb") as stream:
                hdr = stream.read(64)
                if suffix:
                    stream.seek(int.from_bytes(hdr[60:64], "little"))
                    good = hdr[:2] == b"MZ" and stream.read(6) == b"PE\x00\x00\x64\x86"
                else:
                    good = (hdr[:6] == b"\x7fELF\x02\x01" and hdr[18:20] == b">\x00"
                            or product == "editor" and name == main and hdr.startswith(b"#!"))
                if not good:
                    raise B3DError("CAPABILITY_UNAVAILABLE", "入口與平台不符。", {"path": str(path)})
    return entries


def world_data(base, targets):
    revisions, content = {}, {}
    for target in targets:
        key = digest(target.encode())
        pointer = base/"worlds"/key
        if not pointer.is_file():
            if target != "coast":
                raise B3DError("NOT_FOUND", "請先編譯選用世界。", {"world_id":target})
            revisions[target] = {"source": "embedded", "world_revision": None}
            continue
        revision = checked(pointer.read_text("ascii"))
        raw = (base/"manifests"/revision).read_bytes()
        manifest = json.loads(raw)
        if digest(raw) != revision or manifest["world_id"] != target:
            raise B3DError("PLAN_EXPIRED", "世界清單不同。")
        if not manifest.get("release"):
            raise B3DError("PERMISSION_DENIED", "請先以 release 模式編譯選用世界。", {"world_id":target})
        revisions[target] = {"source": "game.asset.compile", "world_revision": revision}
        scene = {}
        for kind, blocks in manifest["blocks"].items():
            scene[kind] = {}
            for name, block in blocks.items():
                raw = (base/"blocks"/checked(block)).read_bytes()
                if digest(raw) != block:
                    raise B3DError("PLAN_EXPIRED", "世界資料塊不同。")
                scene[kind][name] = json.loads(raw)["value"]
        scene["_b3d_world"] = {"world_id": target, "world_revision": revision}
        payload = encode(scene)
        revisions[target]["content_sha256"] = digest(payload)
        content[f"worlds/{key}.json"] = payload
    return revisions, content


def make_plan(root, path, request, params, targets):
    entry = params.get("entry_world_id", targets[0] if len(targets) == 1 else None)
    if entry not in targets:
        raise B3DError("INVALID_ARGUMENT", "請指定集合內的入口世界。")
    with closing(store.connect(root)) as db:
        workspace, revision = db.execute("SELECT workspace_id,head FROM workspace").fetchone()
    if request.get("base_revision") not in (None, revision):
        raise B3DError("REVISION_CONFLICT", "工作空間已變更。", {"current_revision": revision})
    worlds, content = world_data(path.parent/"assets", targets)
    locks, missing, size = [], [], 0
    handshakes, saves = [], []
    for product, platform in MATRIX:
        if product not in params["products"] or platform not in params["platforms"]:
            continue
        default = PROJECT/".runtime"/"game"/("build" if platform == "windows-x64" else "linux")
        folder = root / params.get("build_dirs", {}).get(platform, default)
        files = {}
        for name, src in inputs(folder, product, platform).items():
            if not src.is_file():
                missing.append(str(src))
                continue
            size += src.stat().st_size
            files[name] = file_digest(src)
        if product in ("player","server"):
            network = None
            if "handshake.json" in files:
                network = json.loads((folder/"handshake.json").read_bytes())
                if set(network) != {"network_version","schema_digest","action_digest",
                                    "simulation_digest","physics_profile","tick_rate"}:
                    raise B3DError("INVALID_ARGUMENT","網路握手欄位不完整。")
            handshakes.append(network)
        if product == "player":
            marker = folder/"b3d-save-format.txt"
            version = marker.read_text("ascii").strip() if marker.exists() else "island.save.1"
            if version not in ("island.save.1","island.save.2"):
                raise B3DError("INVALID_ARGUMENT","不支援的玩家存檔版本。")
            if marker.exists():
                files["@b3d-save-format.txt"] = file_digest(marker)
            saves.append(version)
        if product in ("editor", "player"):
            size += sum(map(len, content.values()))
        for tool in ("CMakeCache.txt", "b3d-modules.txt"):
            if (folder/tool).exists():
                files["@"+tool] = file_digest(folder/tool)
        locks.append(dict(product=product, platform=platform, files=files))
    if not locks:
        raise B3DError("INVALID_ARGUMENT", "缺少有效的產品與平台。")
    if any(lock != handshakes[0] for lock in handshakes):
        raise B3DError("REVISION_CONFLICT","平台間網路握手不相容。")
    if len(set(saves))>1:
        raise B3DError("REVISION_CONFLICT","平台間玩家存檔格式不相同。")
    if "coast" in worlds and worlds["coast"]["source"] == "embedded":
        # The CMake cache records absolute build paths. It still locks the plan,
        # but relocating an otherwise identical build cannot change the world.
        worlds["coast"]["world_revision"] = digest([
            {**row, "files": {key: value for key, value in row["files"].items()
                              if key != "@CMakeCache.txt"}}
            for row in locks if row["product"] in ("player","server")])
    trial = None
    packaging = [file_digest(Path(archive.__file__)), file_digest(Path(__file__))]
    if "validation_id" in params:
        from . import m20_research
        from .m19state import directory, locked
        d = directory(root, request)
        with locked(d):
            trial = m20_research.summarize(d, params["validation_id"], locks)
        packaging.append(file_digest(Path(m20_research.__file__)))
    plan = dict(workspace=workspace, branch=request.get("branch","main"), targets=targets,
                base_revision=revision, entry_world_id=entry, parameters=params, worlds=worlds,
                validation=trial, locks=locks, missing=missing, input_bytes=size, can_build=not missing,
                network=handshakes[0] if handshakes else None,
                save_format=saves[0] if saves else None,
                packaging=digest(packaging),
                peak_memory=None)
    return dict(plan, plan_id=digest(plan)), content


def assemble(root, path, request, plan, content):
    if not plan["can_build"]:
        raise B3DError("CAPABILITY_UNAVAILABLE", "候選輸入不完整。", {"missing":plan["missing"]})
    need = plan["input_bytes"]*2 + len(plan["locks"])*(4<<20)
    if shutil.disk_usage(path).free < need:
        raise B3DError("RESOURCE_EXHAUSTED", "暫存空間不足。", {"required_bytes": need})
    params = plan["parameters"]
    work = path/"partial"/plan["plan_id"]
    work.mkdir(parents=True, exist_ok=True)
    packages, items = [], []
    cancel = path.parent/(request["request_id"]+".cancel")
    for lock in plan["locks"]:
        product, platform = lock["product"], lock["platform"]
        item = {"product": product, "platform": platform}
        items.append(item)
        if cancel.exists():
            item["status"] = "cancelled"
            continue
        default = PROJECT/".runtime"/"game"/("build" if platform == "windows-x64" else "linux")
        folder = root/params.get("build_dirs", {}).get(platform, default)
        ext = ".zip" if platform == "windows-x64" else ".tar.gz"
        filename = f"b3d-{product}-{platform}{ext}"
        try:
            with TemporaryDirectory(dir=path) as tmp:
                stage = Path(tmp)
                sources = inputs(folder, product, platform)
                if set(sources) != {name for name in lock["files"] if not name.startswith("@")}:
                    raise B3DError("PLAN_EXPIRED", "封裝期間產品檔案集合已變更。")
                for name, src in sources.items():
                    dst = stage/name
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        os.link(src, dst)
                    except OSError:
                        with src.open("rb") as original, dst.open("xb") as copy:
                            shutil.copyfileobj(original, copy)
                    if file_digest(dst) != lock["files"].get(name):
                        raise B3DError("PLAN_EXPIRED", "封裝期間輸入已變更。")
                if product in ("editor","player"):
                    for name, payload in content.items():
                        (stage/name).parent.mkdir(parents=True, exist_ok=True)
                        with (stage/name).open("xb") as stream:
                            stream.write(payload)
                guide = {
                    "player": "執行 b3d-player 開始離線遊戲，WASD 行走，滑鼠轉向，空白鍵跳躍，E 互動，Esc 離開。\n"
                              "F5 快速存檔，F9 讀取。可指定 --save <外部檔案> 和 --load <外部檔案>。\n"
                              "Linux 存檔請放在允許私人檔案權限的目錄，如使用者家目錄。\n"
                              "網路 CLI 使用 b3d-client --schema 查閱操作，以 --root <資料目錄> --request 送出請求。\n"
                              "以 --headless --trace <外部檔案> --ticks 36000 記錄模擬，--headless --replay <檔案> 重播。\n"
                              "預設載入封裝入口。用 b3d-player --list-worlds 查看包內內容，--world <ID> 選用其他世界。\n"
                              "用 --content <JSON 路徑> 可單獨指定外部內容。各內容沿用海島任務與模擬。\n",
                    "server": "b3d-server --schema 查詢操作。以 --root <資料目錄> --request 從 stdin 送入單行 JSON。\n",
                    "editor": "執行 b3d-editor 選擇工作空間或建立燈塔範例。以 schema game.editor.open 查詢開啟參數。\n"
                              "在本資料夾由 Python 啟動同版 CLI，建立新工作空間後匯入範例。\n"
                              + ("python\\python.exe" if platform=="windows-x64" else "python3")
                              + " -B -m b3d workspace init harbor --path <新工作空間> --json\n"
                              + ("python\\python.exe" if platform=="windows-x64" else "python3")
                              + " -B -m b3d game asset import harbor --path <game/editor/sample.gltf的絕對路徑> "
                                "--format gltf --workspace <新工作空間> --idempotency-key import-harbor --json\n",
                    "sdk": "以 b3d-sdk doctor 診斷工具鏈，見 docs/M20_SDK.md。\n",
                }
                backends = player_backends(stage, platform) if product == "player" else ()
                editor_modules = set()
                dxr = False
                if product == "editor":
                    for tool in ("CMakeCache.txt", "b3d-modules.txt"):
                        expected = lock["files"].get("@"+tool)
                        if not expected:
                            continue
                        data = (folder/tool).read_bytes()
                        if digest(data) != expected:
                            raise B3DError("PLAN_EXPIRED","編輯器建置設定已變更。")
                        if tool == "b3d-modules.txt":
                            editor_modules.update(data.decode("utf8").splitlines())
                        else:
                            dxr = b"B3D_ADVANCED_DXR:BOOL=ON" in data.splitlines()
                with (stage/"QUICKSTART.txt").open("x",encoding="utf-8",newline="\n") as f:
                    f.write("B3D 本地候選，未授權散布。\n"+guide[product])
                    if "lighting" in editor_modules and (stage/"b3d/m11_bake.py").is_file():
                        f.write("材質烘焙請查 b3d-editor schema game.material.bake，並指定另裝的 Blender 路徑。\n")
                        if platform=="linux-x64":
                            f.write("Linux 材質與貼圖需要 GdkPixbuf 2、GObject 及 GLib 2。\n")
                    if dxr and "advanced" in editor_modules:
                        f.write("硬體射線比較請查 game.render.trace 的 scene.dxr，需支援 DXR 1.1 的裝置。\n")
                    if (stage/"b3d-player-backends.txt").exists():
                        f.write("繪圖可指定 b3d-player --backend <名稱>，本包提供 " + "、".join(backends) + "。\n")
                    if product=="player" and plan["save_format"]=="island.save.2":
                        f.write("以 b3d-player --migrate-save <舊檔> <新檔> 轉換舊進度副本。回退時用舊檔開啟。\n")
                    f.write("安裝工具請執行 b3d-install schema。請將存檔與工作空間保存在程式目錄外。\n")
                metadata = dict(plan_id=plan["plan_id"], worlds=plan["worlds"],
                                entry_world_id=plan["entry_world_id"], module_abi="game/plugins/abi.hpp",
                                python_editor=product=="editor", system_requirements=requirements(product,platform,backends,editor_modules),
                                asset_sources=list(content) if product in ("editor","player") else [],
                                network=plan["network"] if product in ("player","server") else None,
                                save_format=plan["save_format"] if product=="player" else None,
                                replay_format="island.trace.1" if product=="player" else None)
                record = archive.pack(stage, work/filename, product, platform, metadata)
                packages.append(dict(record, filename=filename))
                item.update(status="succeeded", artifact_id=record["artifact_id"])
        except (OSError, ValueError) as exc:
            item.update(status="failed", reason=str(exc))
    if cancel.exists() or len(packages) != len(items):
        raise B3DError("CANCELLED" if cancel.exists() else "EXECUTION_FAILED",
                       "發行組未完成。", {"items": items, "partial_path":str(work)})
    current, _ = make_plan(root, path, request, params, plan["targets"])
    if current != plan:
        raise B3DError("PLAN_EXPIRED", "建立期間輸入已變更。")
    index = dict(plan_id=plan["plan_id"], targets=plan["targets"], entry_world_id=plan["entry_world_id"],
                 worlds=plan["worlds"], base_revision=plan["base_revision"], packages=packages,
                 notes=params.get("notes",""), validation=plan["validation"], upgrade_from=[],
                 compatibility={"network":plan["network"],
                                "save":plan["save_format"],
                                "replay":"island.trace.1" if "player" in params["products"] else None},
                 external_distribution=False)
    rid = index["release_id"] = digest(index)
    final = path/rid
    with TemporaryDirectory(dir=path) as tmp:
        ready = Path(tmp)/rid
        ready.mkdir()
        for package in packages:
            name = package["filename"]
            shutil.copyfile(work/name, ready/name)
            archive.verify(ready/name, package)
        (ready/"index.json").write_bytes(encode(index))
        try:
            ready.rename(final)
        except OSError:
            if not (final/"index.json").is_file() or (final/"index.json").read_bytes() != encode(index):
                raise
            for package in packages:
                archive.verify(final/package["filename"], package)
    return dict(release_id=rid, index_path=str(final/"index.json"), items=items)


def requirements(product, platform, backends=(), editor_modules=()):
    deps = ["Windows x64"] if platform == "windows-x64" else ["Linux x86_64", "libcrypto.so.3", "libstdc++.so.6"]
    if "vulkan" in backends:
        deps.append("Vulkan 1.3 (vulkan-1.dll)" if platform=="windows-x64" else "Vulkan 1.3 (libvulkan.so.1)")
    if "d3d12" in backends:
        deps.append("Direct3D 12")
    if platform == "linux-x64":
        if product == "player":
            deps.append("libSDL2-2.0.so.0")
        if product == "editor":
            deps.extend(["python3","python3-tk"])
            if "lighting" in editor_modules:
                deps.extend(["libgdk_pixbuf-2.0.so.0","libgobject-2.0.so.0","libglib-2.0.so.0"])
    if product == "sdk":
        deps.extend(["MSVC" if platform == "windows-x64" else "Clang", "CMake", "Ninja"])
    return deps


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def audit(path, index):
    checked_cells = {}
    failures = []
    locks = []
    for row in index["packages"]:
        pair = row["product"], row["platform"]
        if pair not in MATRIX or pair in checked_cells or Path(row["filename"]).name != row["filename"]:
            raise B3DError("EXECUTION_FAILED", "索引含不合法的產品或路徑。")
        cell = dict(product=pair[0], platform=pair[1], archive="passed", machine="unverified")
        checked_cells[pair] = cell
        try:
            source = path/index["release_id"]/row["filename"]
            archive._reject_link(source)
            manifest = archive.verify(source, row)
            if manifest["plan_id"] != index["plan_id"] or manifest["worlds"] != index["worlds"]:
                raise ValueError("發行計畫或世界鎖不同。")
            if index.get("validation") is not None:
                locks.append(dict(product=pair[0], platform=pair[1],
                                  files={f["path"]: f["sha256"] for f in manifest["files"]}))
        except (ValueError, OSError, KeyError) as exc:
            cell.update(archive="failed", reason=str(exc))
            failures.append(cell)
    trial = index.get("validation")
    if trial is not None and not failures:
        from .m20_research import summarize
        if not trial.get("validation_id") or summarize(path.parent/"trial", trial["validation_id"], locks) != trial:
            raise B3DError("PLAN_EXPIRED", "發行索引與研究證據不符，請重新規劃。")
    cells = [checked_cells.get(k, dict(product=k[0], platform=k[1], archive="absent",
                                      machine="unverified")) for k in MATRIX]
    return dict(release_id=index["release_id"], time=timestamp(), items=cells, failures=failures,
                preview=bool(checked_cells) and not failures, stable=False,
                blockers=["independent_machine_evidence", "distribution_rights", "signature"])


def transact(path, request, index, *, evidence_dir=None, workspace_root=None):
    rid = index["release_id"]
    params = request["parameters"]
    op = request["operation"].split(".")[-1]
    scope = digest(index["targets"])
    history_path = path/"history.db"
    if history_path.resolve() != history_path:
        raise B3DError("PERMISSION_DENIED", "發行歷史不可改指其他位置。")
    if op == "inspect":
        from .m20_inspect import inspect_release
        return inspect_release(path, request, index)
    url = history_path.as_uri()+"?mode=rwc"
    with closing(sqlite3.connect(url, uri=True, timeout=90)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS reports(id TEXT, report TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS events(scope TEXT, channel TEXT, generation INTEGER,"
                   "event TEXT, PRIMARY KEY(scope,channel,generation))")
        if (op == "verify" and "stable_intent" in params) or params.get("channel") == "stable":
            from . import m20_stable
            return m20_stable.transact(db, path, workspace_root, request, index)

        def recheck():
            try:
                return audit(path, index)
            except (B3DError, KeyError, ValueError, TypeError, OSError) as exc:
                if isinstance(exc, B3DError) and index.get("validation") is not None:
                    failed = dict(release_id=rid, time=timestamp(), preview=False, stable=False,
                                  items=[], failures=[{"code": exc.code}], blockers=["research_validation"])
                    db.execute("INSERT INTO reports VALUES(?,?)", (rid, encode(failed)))
                    db.commit()
                else:
                    from .m20_stable import revoke_intent
                    revoke_intent(db, rid, "EXECUTION_FAILED")
                raise

        if op == "verify":
            report = recheck()
            if evidence_dir is not None:
                from .m20_evidence import attach
                attach(report, evidence_dir, index, params.get("evidence_manifest_sha256"))
            db.execute("INSERT INTO reports VALUES(?,?)", (rid, encode(report)))
            db.commit()
            if not report["preview"]:
                raise B3DError("EXECUTION_FAILED", "候選校驗不通過。", {"report": report})
            return dict(report=report, items=report["items"])
        channel = params["channel"]
        if channel != "preview":
            raise B3DError("PERMISSION_DENIED", "不支援此發行通道。")
        history = [json.loads(e) for e, in db.execute(
            "SELECT event FROM events WHERE scope=? AND channel=? ORDER BY generation", (scope,channel))]
        latest = history[-1] if history else {"generation":0,"release_id":None}
        if (params["expected_generation"], params["expected_release_id"]) != (
                latest["generation"],latest["release_id"]):
            raise B3DError("REVISION_CONFLICT", "通道代次已改變。", {"current": latest})
        if op == "rollback" and not any(e["release_id"] == rid for e in history[:-1]):
            raise B3DError("INVALID_ARGUMENT", "該候選尚未在此通道啟用。")
        row = db.execute("SELECT report FROM reports WHERE id=? ORDER BY rowid DESC LIMIT 1", (rid,)).fetchone()
        if not row or not json.loads(row[0])["preview"]:
            raise B3DError("EXECUTION_FAILED", "缺少通過的最新校驗報告。")
        fresh = recheck()
        if not fresh["preview"]:
            db.execute("INSERT INTO reports VALUES(?,?)", (rid, encode(fresh)))
            db.commit()
            raise B3DError("EXECUTION_FAILED", "發行檔已變更。", {"report":fresh})
        event = dict(operation=op, time=timestamp(), actor=getpass.getuser(), channel=channel,
                     generation=latest["generation"]+1, release_id=rid, previous=latest["release_id"],
                     targets=index["targets"], branch=request.get("branch","main"),
                     report_digest=digest(row[0]), reason=params.get("reason",op),
                     existing_sessions="unchanged", save_migration="none")
        db.execute("INSERT INTO events VALUES(?,?,?,?)",(scope,channel,event["generation"],encode(event)))
        return {"event":event}


def execute(root, request):
    path = game.data_root(root, request.get("branch","main"))/"release"
    params = request["parameters"]
    targets = sorted(request["targets"])
    op = request["operation"].split(".")[-1]
    if not targets or len(targets) != len(set(targets)):
        raise B3DError("INVALID_ARGUMENT", "請指定非空且不重複的世界集合。")
    if path.resolve() != path:
        raise B3DError("PERMISSION_DENIED", "發行目錄不可改指其他位置。")
    try:
        if op == "plan":
            plan,_ = make_plan(root, path, request, params, targets)
            path.mkdir(parents=True, exist_ok=True)
            temporary = path/(uuid4().hex+".tmp")
            temporary.write_bytes(encode(plan))
            temporary.replace(path/(plan["plan_id"]+".json"))
            return {"plan_id":plan["plan_id"],"plan":plan}
        if op == "build":
            pid = checked(params["plan_id"])
            plan = read_lock(path/(pid+".json"),"plan_id",pid,targets)
            current, content = make_plan(root, path, request, plan["parameters"], targets)
            if current != plan:
                raise B3DError("PLAN_EXPIRED", "計畫輸入已變動。", {"current_plan_id":current["plan_id"]})
            return assemble(root, path, request, plan, content)
        rid = checked(params["release_id"])
        if op == "inspect" and (path/rid/"index.json").resolve() != path/rid/"index.json":
            raise B3DError("PERMISSION_DENIED", "發行索引不可改指其他位置。")
        try:
            index = read_lock(path/rid/"index.json", "release_id", rid, targets)
        except (B3DError, KeyError, ValueError, TypeError, OSError) as exc:
            if ((op == "verify" or params.get("channel") == "stable") and
                    not (isinstance(exc, B3DError) and exc.code == "INVALID_ARGUMENT")):
                from .m20_stable import failed_index
                failed_index(path, rid, targets)
            raise
        evidence_dir = None
        if op == "verify":
            if "evidence_dir" in params:
                evidence_dir = root / params["evidence_dir"]
            elif "evidence_manifest_sha256" in params:
                raise B3DError("INVALID_ARGUMENT", "證據清單摘要需要 evidence_dir。")
        if op != "inspect" and index.get("validation") is not None:
            from .m19state import directory, locked
            # 通道交易提交前，不能有另一筆 M19 驗證取代已核對的報告。
            with locked(directory(root, request)):
                return transact(path, request, index, evidence_dir=evidence_dir, workspace_root=root)
        return transact(path, request, index, evidence_dir=evidence_dir, workspace_root=root)
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
        code = "RESOURCE_EXHAUSTED" if getattr(exc,"errno",None)==28 else "EXECUTION_FAILED"
        raise B3DError(code, "發行資料無法核對。", {"reason":str(exc)}) from exc

