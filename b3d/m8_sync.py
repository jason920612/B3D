"""場景同步日誌與私有工作副本，按分支及場景分開上鎖。"""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import B3DError, game, m8_store as store, m8_sync_model as model


def _required(mapping, name):
    value = mapping.get(name)
    if not value:
        raise B3DError("INVALID_ARGUMENT", "未指定必要欄位。", {"field": name})
    return value


def _token(kind):
    return kind + "_" + uuid4().hex


def _params(root, source):
    meta = source["asset"].get("metadata", {})
    params = {**source["params"], "workspace": str(root)}
    if meta.get("build_id"):
        params["build_id"] = meta["build_id"]
    return params


def _observe(root, branch, instance):
    req = dict(protocol="1.0", request_id=_token("capture"), branch=branch, targets=[instance],
               operation="game.player.observe", parameters={"player_id": "p1"})
    return game.execute_native(root, req)["items"][0]


def _entities(root, branch, state, ids):
    result = {}
    for start in range(0, len(ids), 256):
        batch = ids[start:start + 256]
        while batch:
            req = dict(protocol="1.0", request_id=_token("entities"), branch=branch,
                       targets=[state["instance_id"]], operation="game.play.entities",
                       parameters={"expected_tick": state["tick"], "entity_ids": batch})
            try:
                snapshot = game.execute_native(root, req)["items"][0]
            except B3DError as exc:
                missing = exc.details.get("entity_id")
                if exc.code != "NOT_FOUND" or missing not in batch:
                    raise
                batch.remove(missing)
                continue
            if any(snapshot[k] != state[k] for k in ("instance_id", "tick", "manifest_digest")):
                raise B3DError("REVISION_CONFLICT", "擷取期間試玩快照已變更。")
            result.update(snapshot["entities"])
            break
    return result


def _capture(root, branch, folder, instance, base, p):
    state = _observe(root, branch, instance)
    if state["instance_id"] != instance or state["tick"] != p["tick"]:
        raise B3DError("REVISION_CONFLICT", "只能擷取指定實例的最新已提交步。",
                       {"latest_tick": state["tick"]})
    if state["manifest_digest"] == "builtin":
        raise B3DError("CAPABILITY_UNAVAILABLE", "內建示範未綁定可寫來源，請使用編譯清單。")
    manifest = store.manifest(folder, state["manifest_digest"])
    refs = [s for s in manifest["sources"] if s["asset_id"] == base["asset_id"]
            and s["revision"] == base["revision"]]
    if len(refs) != 1 or manifest.get("world_id") != state.get("world_id"):
        raise B3DError("REVISION_CONFLICT", "來源基準不屬於此試玩清單。")
    prefix = base["asset_id"] + "::" if len(manifest["sources"]) > 1 else ""
    changes, excluded = [], []
    positions = {state["player_id"]: state["position_m"]}
    if "car_position_m" in state:
        positions["car"] = state["car_position_m"]
    mapped = [e for e in p["entities"] if e.startswith(prefix)
              and e.removeprefix(prefix) in base["asset"]["nodes"]
              and e.removeprefix(prefix) not in positions]
    selected = _entities(root, branch, state, mapped) if "position" in p["fields"] else {}
    mount = refs[0].get("transform")
    for entity in p["entities"]:
        local = entity.removeprefix(prefix)
        node = base["asset"]["nodes"].get(local) if entity.startswith(prefix) else None
        for field in p["fields"]:
            reason = None
            if field != "position":
                reason = "transient_or_unsupported"
            elif not node:
                reason = "no_persistent_source"
            elif local in positions:
                value = model.local_position(base["asset"], mount, local, positions[local])
                changes.append(dict(entity_id=local, field=field, value=value))
            elif entity in selected:
                parent = node.get("parent")
                observed = selected[entity]
                if observed["parent"] != (prefix + parent if parent is not None else None):
                    reason = "parent_changed"
                else:
                    value = observed["position_m"]
                    if parent is None and mount:
                        value = model.local_position(base["asset"], mount, local, value)
                    changes.append(dict(entity_id=local, field=field, value=value))
            else:
                reason = "no_committed_value"
            if reason:
                excluded.append(dict(entity_id=entity, field=field, reason=reason))
    return changes, dict(instance_id=instance, tick=state["tick"], manifest_digest=state["manifest_digest"],
                         excluded=excluded)


def _overrides(source, asset, changes):
    rows = {(c["entity_id"], c["field"]): c for c in source["params"].get("generated_overrides", [])}
    for change in changes:
        entity, key = change["entity_id"], change["field"]
        mapping = source["source_map"][entity]
        if not mapping["source"].get("generated") and mapping["fields"]["matrix"]["write"] != "override":
            continue
        if key == "delete":
            rows = {k: v for k, v in rows.items() if k[0] != entity}
        elif key in ("matrix", "position") and (entity, "matrix" if key == "position" else "position") in rows:
            rows.pop((entity, "position"), None)
            key = "matrix"
            change = dict(change, field=key, value=asset["nodes"][entity]["matrix"])
        elif key == "materials":
            rows.pop((entity, "base_color"), None)
        rows[entity, key] = change
    return list(rows.values())


class Journal:
    def __init__(self, db, directory, root, branch, folder, scene, request):
        self.db, self.directory = db, directory
        self.root, self.branch, self.folder, self.scene = root, branch, folder, scene
        self.request, self.p = request, request["parameters"]
        self.actor = self.p.get("actor", self.p.get("connection_id", "cli"))
        self.revision = request.get("base_revision")
        self.current = store.read(folder, scene)
        self.cursor = db.execute("SELECT coalesce(max(seq),0) FROM events").fetchone()[0]

    def check_cancelled(self):
        rid = self.request.get("request_id", "")
        if re.fullmatch(r"game_[0-9a-f]{32}", rid) and (self.folder.parent / (rid + ".cancel")).exists():
            raise B3DError("CANCELLED", "已於來源發布前取消。")

    def put(self, kind, key, obj):
        self.db.execute("INSERT OR REPLACE INTO entries VALUES(?,?,?)", (kind, key, store.encode(obj)))

    def get(self, kind, key, optional=False):
        row = self.db.execute("SELECT body FROM entries WHERE kind=? AND id=?", (kind, key)).fetchone()
        if not row and not optional:
            raise B3DError("NOT_FOUND", "此場景沒有指定的紀錄。", {"kind": kind, "id": key})
        return json.loads(row[0]) if row else None

    def attach(self):
        from . import m8_blend, m8_gui
        source = self.current
        if self.revision:
            source = store.read(self.folder, self.scene, self.revision)
        path = Path(source["path"])
        if path.suffix.lower() != ".blend":
            raise B3DError("CAPABILITY_UNAVAILABLE", "連接 Blender 需先匯入原生場景。")
        params = _params(self.root, source)
        info = m8_blend.resolve(params)
        cid = _token("conn")
        # Blender 及其外掛可能仍有 MAX_PATH 限制，連線 ID 已全域唯一。
        copy = self.root.resolve() / ".b3d" / "game-work" / cid / "work.blend"
        if copy.resolve() != copy:
            raise B3DError("PERMISSION_DENIED", "工作副本不可重新導向。")
        store.write(copy, store.load(path, source["source_digest"]))
        connection = dict(connection_id=cid, revision=source["revision"], working_copy=str(copy),
                          mode=self.p.get("mode", "background"), build_id=info["build_id"],
                          status="connected", actor=self.actor, sequence=0)
        snapshot = model.fields(source["asset"])
        if connection["mode"] == "interactive":
            connection.update(m8_gui.launch(self.root, self.branch, self.scene, info, copy, cid,
                                           source["revision"], fields=snapshot, cursor=self.cursor,
                                           scene=source["asset"].get("metadata", {}).get("scene") or params.get("scene"),
                                           dependencies=source["asset"].get("dependencies")))
        self.put("connection", cid, connection)
        return dict(connection, fields=snapshot, supported_fields=list(model.FIELDS), cursor=self.cursor)

    def detach(self):
        from . import m8_gui
        cid = self.p["connection_id"]
        connection = self.get("connection", cid)
        if connection["mode"] == "interactive":
            m8_gui.disconnect(connection["working_copy"])
        connection["status"] = "offline"
        self.put("connection", cid, connection)
        return connection

    def pull(self):
        cursor = self.p.get("cursor", 0)
        rows = self.db.execute("SELECT seq,body FROM events WHERE seq>? ORDER BY seq", (cursor,))
        events = [dict(json.loads(body), sequence=seq) for seq, body in rows]
        result = dict(revision=self.current["revision"], fields=model.fields(self.current["asset"]),
                    source_map=self.current["source_map"], events=events, cursor=self.cursor,
                    resync=cursor > self.cursor or bool(self.revision and
                        (events[-1]["revision"] if events else self.revision) != self.current["revision"]))
        if "connection_id" in self.p:
            result["expected_sequence"] = self.get("connection", self.p["connection_id"])["sequence"] + 1
        return result

    def conflict(self, proposal, conflicts):
        cid = _token("conflict")
        parent = self.current.get("transaction_id")
        event = self.get("event", parent, True) if parent else None
        record = dict(conflict_id=cid, revision=self.current["revision"], proposal=proposal,
                      conflicts=conflicts, current_actor=event["actor"] if event else "import")
        self.put("conflict", cid, record)
        raise B3DError("REVISION_CONFLICT", "來源與提案有相依寫入，請檢閱雙方候選。", record)

    def propose(self, base, changes, **extra):
        pid = _token("proposal")
        proposal = dict(proposal_id=pid, base_revision=base["revision"], changes=changes,
                        actor=self.actor, connection_id=self.p.get("connection_id"), **extra)
        if changes:
            effective, conflicts = model.compare(base, self.current, changes)
            if conflicts:
                self.put("proposal", pid, proposal)
                self.conflict(proposal, conflicts)
            if effective:
                model.apply(self.current, effective)
        proposal["impact"] = [dict(entity_id=c["entity_id"], field=c["field"],
                                   source=base["source_map"][c["entity_id"]]["fields"].get(c["field"]))
                              for c in changes]
        self.put("proposal", pid, proposal)
        return dict(proposal, revision=self.current["revision"])

    def resolve(self):
        p = self.p
        record = self.get("conflict", p["conflict_id"])
        original = record["proposal"]
        if record.get("replacement"):
            raise B3DError("REVISION_CONFLICT", "此衝突已有解決提案。", record)
        if p["reviewed_revision"] != record["revision"] or self.revision != record["revision"]:
            raise B3DError("REVISION_CONFLICT", "已閱基準不符。", record)
        if self.current["revision"] != self.revision:
            base = store.read(self.folder, self.scene, original["base_revision"])
            _, conflicts = model.compare(base, self.current, original["changes"])
            self.conflict(original, conflicts)
        keys = {(c["entity_id"], c["field"]) for c in record["conflicts"]}
        changes = [c for c in original["changes"] if (c["entity_id"], c["field"]) not in keys]
        if p["choice"] == "manual":
            manual = _required(p, "changes")
            if {(c["entity_id"], c["field"]) for c in manual} != keys:
                raise B3DError("INVALID_ARGUMENT", "手動解決須逐一指定原有衝突欄位。")
            changes += manual
        elif p["choice"] == "proposed":
            changes = original["changes"]
        elif p["choice"] != "current":
            raise B3DError("INVALID_ARGUMENT", "選擇 current、proposed 或 manual。")
        resolved = self.propose(self.current, changes, resolves=p["conflict_id"])
        record["replacement"] = resolved["proposal_id"]
        original["replacement"] = resolved["proposal_id"]
        self.put("conflict", p["conflict_id"], record)
        self.put("proposal", original["proposal_id"], original)
        return resolved

    def publish(self, changes, tx):
        from .m8_compile import validate
        source = self.current
        path = Path(source["path"])
        store.load(path, source["source_digest"])
        params = _params(self.root, source)
        asset = model.apply(source, changes)
        ordered = sorted(changes, key=lambda item: item["field"] == "base_color")
        with TemporaryDirectory() as temp:
            if path.suffix.lower() == ".blend":
                from . import m8_blend
                dest = Path(temp, "updated.blend")
                asset = m8_blend.apply_edits(path, dest, ordered, params)
                path = dest
            validate(asset)
            params["generated_overrides"] = _overrides(source, asset, ordered)
            self.check_cancelled()
            return store.publish(self.folder, self.scene, asset, path, params,
                                 source["revision"], transaction_id=tx)

    def commit(self):
        pid = _required(self.p, "proposal_id")
        if "changes" in self.p or "undo" in self.p:
            raise B3DError("INVALID_ARGUMENT", "提交時不可改動原提案。")
        proposal = self.get("proposal", pid)
        if proposal["base_revision"] != self.revision or proposal.get("replacement"):
            raise B3DError("REVISION_CONFLICT", "基準或提案已失效。", proposal)
        tx = "tx_" + pid.removeprefix("proposal_")
        receipt = self.get("event", tx, True)
        if receipt:
            return receipt
        base = store.read(self.folder, self.scene, self.revision)
        # 發布與本機收據之間若程序失聯，以固定交易 ID 沿版本鏈找回該次結果。
        entry = self.current
        while entry["revision"] != self.revision and entry.get("transaction_id") != tx:
            if not entry.get("base_revision"):
                raise B3DError("REVISION_CONFLICT", "提案基準不在目前版本鏈。")
            entry = store.read(self.folder, self.scene, entry["base_revision"])
        recovered = entry.get("transaction_id") == tx
        before = store.read(self.folder, self.scene, entry["base_revision"]) if recovered else self.current
        changes, conflicts = model.compare(base, before, proposal["changes"]) if proposal["changes"] else ([], [])
        if conflicts:
            self.conflict(proposal, conflicts)
        published = entry if recovered else self.publish(changes, tx) if changes else before
        event = dict(transaction_id=tx, proposal_id=pid, revision=published["revision"],
                     base_revision=before["revision"], actor=proposal["actor"], committed_by=self.actor,
                     connection_id=proposal["connection_id"], changes=changes, unchanged=not changes,
                     compiled=False)
        event["cursor"] = self.db.execute("INSERT INTO events(body) VALUES(?)", (store.encode(event),)).lastrowid
        self.put("event", tx, event)
        return event

    def undo(self, tx):
        event = self.get("event", tx)
        if not event["changes"] or any(c["field"] == "delete" for c in event["changes"]):
            raise B3DError("CAPABILITY_UNAVAILABLE", "刪除實體須另行還原資產，不能以欄位逆轉。")
        if self.revision != self.current["revision"]:
            raise B3DError("REVISION_CONFLICT", "請先取得撤銷時的最新基準。")
        before = model.fields(store.read(self.folder, self.scene, event["base_revision"])["asset"])
        inverse = [dict(c, value=before[c["entity_id"]][c["field"]]) for c in event["changes"]]
        origin = store.read(self.folder, self.scene, event["revision"])
        return self.propose(origin, inverse, undo=tx)

    def dispatch(self, target):
        self.check_cancelled()
        op, p = self.request["operation"], self.p
        if op == "game.blender.attach":
            return self.attach()
        if op == "game.blender.detach":
            return self.detach()
        conn = self.get("connection", p["connection_id"]) if p.get("connection_id") else None
        if conn and conn["status"] != "connected":
            raise B3DError("REVISION_CONFLICT", "連線已離線，請由另一個終端接手提案。")
        if p.get("busy"):
            return dict(status="busy", cursor=self.cursor, revision=self.current["revision"])
        if op == "game.edit.sync" and p["action"] == "pull":
            return self.pull()
        _required(self.request, "base_revision")
        _required(self.request.get("options", {}), "idempotency_key")
        if op == "game.edit.resolve":
            return self.resolve()
        if op == "game.edit.sync" and p["action"] == "commit":
            return self.commit()
        base = store.read(self.folder, self.scene, self.revision)
        if op == "game.play.capture":
            changes, extra = _capture(self.root, self.branch, self.folder, target, base, p)
            return self.propose(base, changes, **extra) if changes else dict(extra, proposal_id=None)
        if op != "game.edit.sync" or p["action"] != "propose" or ("changes" in p) == ("undo" in p):
            raise B3DError("INVALID_ARGUMENT", "請指定 changes 或 undo 其中之一。")
        if "sequence" in p and (not conn or p["sequence"] != conn["sequence"] + 1):
            raise B3DError("REVISION_CONFLICT", "序號中斷，請先拉取快照。",
                           {"resync": True, "expected_sequence": conn["sequence"]+1 if conn else None})
        result = self.undo(p["undo"]) if "undo" in p else self.propose(base, _required(p, "changes"))
        if "sequence" in p:
            self.put("connection", p["connection_id"], dict(conn, sequence=p["sequence"]))
        return result


def _one(root, branch, folder, target, req):
    scene = req["parameters"]["scene_id"] if req["operation"] == "game.play.capture" else target
    directory = folder / "sync" / sha256(scene.encode()).hexdigest()
    directory.mkdir(parents=True, exist_ok=True)
    if directory.resolve() != directory:
        raise B3DError("PERMISSION_DENIED", "同步目錄不可重新導向。")
    key = req.get("options", {}).get("idempotency_key")
    if req["parameters"].get("action") == "pull" or req["parameters"].get("busy"):
        key = None
    signature = store.digest(store.encode([target, req["operation"], req.get("base_revision"), req["parameters"]]))
    with closing(sqlite3.connect(directory / "journal.sqlite3", timeout=90)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS entries(kind TEXT,id TEXT,body BLOB,PRIMARY KEY(kind,id))")
        db.execute("CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY,body BLOB)")
        db.execute("BEGIN IMMEDIATE")
        journal = Journal(db, directory, root, branch, folder, scene, req)
        receipt_key = store.digest(store.encode([key, target]))
        receipt = journal.get("receipt", receipt_key, True) if key else None
        if receipt:
            if receipt["signature"] != signature:
                raise B3DError("IDEMPOTENCY_CONFLICT", "此鍵已用於其他同步內容。")
            return receipt["item"]
        try:
            item = dict(journal.dispatch(target), scene_id=scene)
        except B3DError as exc:
            if "conflict_id" not in exc.details:
                raise
            item = {"error": dict(code=exc.code, message=str(exc), details=exc.details, retryable=exc.retryable)}
        if key:
            journal.put("receipt", receipt_key, dict(signature=signature, item=item))
        return item


def execute(root: Path, request: dict) -> dict:
    branch = request.get("branch", "main")
    folder = game.data_root(root, branch) / "assets"
    items, errors = [], []
    for target in request["targets"]:
        try:
            if target in request["parameters"].get("scheduler", {}).get("cancel", []):
                raise B3DError("CANCELLED", "此目標已取消。")
            item = _one(root, branch, folder, target, request)
        except (OSError, sqlite3.Error, B3DError) as exc:
            if not isinstance(exc, B3DError):
                exc = B3DError("EXECUTION_FAILED", str(exc))
            item = {"error": dict(code=exc.code, message=str(exc), details=exc.details, retryable=exc.retryable)}
        items.append(dict(item, target=target))
        if "error" in item:
            errors.append(item["error"])
    result = dict(items=items, metrics={"succeeded": len(items)-len(errors), "failed": len(errors)})
    if errors:
        if len(items) == 1:
            error = errors[0]
            raise B3DError(error["code"], error["message"], {**error["details"], **result}, error["retryable"])
        raise B3DError("PARTIAL" if len(errors) < len(items) else errors[0]["code"], "同步目標未全部完成。", result)
    return result
