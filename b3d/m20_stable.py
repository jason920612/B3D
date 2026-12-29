"""本機 stable 通道。管理員指定來源，工作空間只可提出交易意向。"""
import importlib.util
from contextlib import closing
import json
import os
from pathlib import Path
import stat
import sqlite3

from . import B3DError, game, m20, m20_approval as approval


def _require(ok, reason):
    if not ok:
        raise B3DError("PERMISSION_DENIED", "本機 stable 條件未滿足。", {"reason": reason})


def _machine_config():
    # Neither CLI parameters, environment variables nor workspace files select this root.
    if os.name == "nt":
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\B3D\M20", 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_WOW64_64KEY) as key:
            raw, kind = winreg.QueryValueEx(key, "StableController")
            _require(kind == winreg.REG_SZ, "controller_type")
    else:
        path = Path("/etc/b3d/m20-stable.json")
        for entry in (*path.parents, path):
            info = entry.lstat()
            kind = stat.S_ISREG if entry == path else stat.S_ISDIR
            _require(info.st_uid == 0 and not info.st_mode & 0o022 and kind(info.st_mode),
                     "controller_permissions")
        raw = path.read_text(encoding="utf-8")

    def unique(pairs):
        value = dict(pairs)
        _require(len(value) == len(pairs), "controller_duplicate")
        return value
    return json.loads(raw, object_pairs_hook=unique)


def _operator():
    if os.name == "nt":
        import ctypes
        name = ctypes.create_unicode_buffer(1024)
        size = ctypes.c_ulong(len(name))
        read_name = ctypes.windll.secur32.GetUserNameExW
        read_name.restype = ctypes.c_ubyte
        _require(read_name(2, name, ctypes.byref(size)) and name.value.strip(), "operator_missing")
        return name.value
    import pwd
    return pwd.getpwuid(os.geteuid()).pw_name


def _binding(root, branch, rid):
    try:
        cfg = _machine_config()
        _require(cfg.keys() == {"schema", "bindings"} and cfg["schema"] == "b3d.stable.controller.1"
                 and type(cfg["bindings"]) is list, "controller_schema")
        _, wid = game._scope(root, branch)
        identity = dict(workspace_root=str(root.resolve(strict=True)), workspace_id=wid,
                        branch=branch, release_id=rid, operator=_operator())
        matches = [row for row in cfg["bindings"] if all(row[k] == v for k, v in identity.items())]
        _require(len(matches) == 1, "controller_binding")
        row = matches[0]
        _require(row.keys() == identity.keys() | {"trust_path", "trust_sha256", "approval_root",
                                                 "qualification"}, "controller_fields")
        for name in ("trust_path", "approval_root"):
            _require(not row[name].replace("\\", "/").startswith("//"), "controller_path")
            path = Path(row[name])
            _require(path.is_absolute() and ".." not in path.parts and path.resolve() == path
                     and not path.is_relative_to(root.resolve()), "controller_path")
        return row
    except (KeyError, OSError, ValueError, AttributeError, TypeError, RuntimeError, ImportError):
        _require(False, "controller_unavailable")


def _qualification(index, inputs):
    path = Path(__file__).resolve().parents[1] / "scripts" / "m20_qualification.py"
    _require(path.resolve(strict=True) == path, "qualification_path")
    spec = importlib.util.spec_from_file_location("b3d._qualification", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.verify(index, inputs)


def _audit(path, index):
    directory = path / index["release_id"]
    lock = directory / "index.json"
    _require(lock.resolve(strict=True) == lock and lock.read_bytes() == m20.encode(index), "index_changed")
    report = m20.audit(path, index)
    if not report["preview"] or any(item["archive"] != "passed" for item in report["items"]):
        raise B3DError("EXECUTION_FAILED", "stable 必須完整通過八包校驗。")
    return report


def _prepare(path, index, binding, conditions):
    report = _audit(path, index)
    pins = approval.trust_pins(trust_path=binding["trust_path"], trust_sha256=binding["trust_sha256"])
    inputs = binding["qualification"]
    _require(all(inputs[key] == value for key, value in pins.items()), "qualification_pins")
    qualification = _qualification(index, inputs)
    sha = m20.digest(index)
    _require(qualification["schema"] == "b3d.qualification.1" and qualification["qualified"] is True
             and qualification["blockers"] == [] and qualification["release_id"] == index["release_id"]
             and qualification["index_sha256"] == sha
             and all(qualification[key] == value for key, value in pins.items()), "qualification_incomplete")
    expected = {(row["product"], row["platform"]): row["artifact_id"] for row in index["packages"]}
    receipts = qualification["receipts"]
    _require(len(receipts) == len(m20.MATRIX) and
             {(r["product"], r["platform"]): r["artifact_id"] for r in receipts
              if r["verified"] is True} == expected, "qualification_matrix")
    scope = dict(workspace_id=binding["workspace_id"], branch=binding["branch"],
                 targets=index["targets"], channel="stable")
    subject = approval.make_subject(release_id=index["release_id"], index_sha256=sha, scope=scope,
                                    conditions=dict(**conditions, **pins, trust_sha256=binding["trust_sha256"],
                                                    qualification_sha256=m20.digest(qualification)))
    for item in report["items"]:
        item["machine"] = "independent"
    report.update(stable_subject=subject, blockers=["external_approvals"], external_distribution=False)
    return report


def _latest(db, rid):
    row = db.execute("SELECT report FROM reports WHERE id=? ORDER BY rowid DESC LIMIT 1", (rid,)).fetchone()
    return json.loads(row[0]) if row else {}


def invalidate(db, rid, code):
    # Commit a negative result independently of the rejected operation. Do not move any pointer.
    failed = dict(release_id=rid, time=m20.timestamp(), preview=False, stable=False,
                  items=[], failures=[{"code": code}], blockers=["reverification_required"])
    db.execute("INSERT INTO reports VALUES(?,?)", (rid, m20.encode(failed)))
    db.commit()


def revoke_intent(db, rid, code):
    if _latest(db, rid).get("stable_subject"):
        invalidate(db, rid, code)


def failed_index(path, rid, targets):
    history = path / "history.db"
    if not history.is_file() or history.resolve() != history:
        return
    with closing(sqlite3.connect(history.as_uri() + "?mode=rw", uri=True, timeout=90)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reports'").fetchone():
            subject = _latest(db, rid).get("stable_subject")
            if subject and subject["scope"]["targets"] == targets:
                invalidate(db, rid, "EXECUTION_FAILED")


def transact(db, path, root, request, index):
    """Called only inside the release DB write transaction (and M19 lock when applicable)."""
    params = request["parameters"]
    rid, branch = index["release_id"], request.get("branch", "main")
    try:
        binding = _binding(root, branch, rid)
    except B3DError as exc:
        revoke_intent(db, rid, exc.code)
        raise
    op = request["operation"].split(".")[-1]
    prepare = op == "verify"
    intent = params["stable_intent"] if prepare else params
    operation = intent["operation"] if prepare else op
    conditions = dict(operation=operation, expected_generation=intent["expected_generation"],
                      expected_release_id=intent["expected_release_id"], reason=intent.get("reason", operation))
    scope = m20.digest(index["targets"])
    history = [json.loads(e) for e, in db.execute(
        "SELECT event FROM events WHERE scope=? AND channel='stable' ORDER BY generation", (scope,))]
    latest = history[-1] if history else dict(generation=0, release_id=None)
    if (conditions["expected_generation"], conditions["expected_release_id"]) != (
            latest["generation"], latest["release_id"]):
        raise B3DError("REVISION_CONFLICT", "通道代次已改變。", {"current": latest})
    if operation == "rollback" and not any(e["release_id"] == rid for e in history[:-1]):
        raise B3DError("INVALID_ARGUMENT", "該候選尚未在此通道啟用。")
    if not prepare:
        prior = _latest(db, rid)
        subject = prior.get("stable_subject")
        _require(prior.get("preview") is True and subject
                 and all(subject["conditions"].get(k) == v for k, v in conditions.items()), "intent_required")
    try:
        report = _prepare(path, index, binding, conditions)
        if not prepare:
            _require(subject == report["stable_subject"], "qualification_changed")
            _audit(path, index)
            receipt = approval.verify_approvals(
                trust_path=binding["trust_path"], trust_sha256=binding["trust_sha256"],
                approval_dir=Path(binding["approval_root"]) / subject["transaction_id"], subject=subject)
            report.update(stable=True, blockers=[], approval_receipt=receipt)
        _require(binding == _binding(root, branch, rid), "controller_changed")
    except B3DError as exc:
        invalidate(db, rid, exc.code)
        raise
    except (OSError, ValueError, KeyError, TypeError, ImportError, AttributeError, RuntimeError):
        invalidate(db, rid, "PERMISSION_DENIED")
        _require(False, "stable_inputs_unavailable")
    encoded = m20.encode(report)
    db.execute("INSERT INTO reports VALUES(?,?)", (rid, encoded))
    if prepare:
        return dict(report=report, items=report["items"])
    event = dict(operation=op, time=m20.timestamp(), actor=binding["operator"], channel="stable",
                 generation=latest["generation"] + 1, release_id=rid, previous=latest["release_id"],
                 targets=index["targets"], branch=branch, workspace_id=binding["workspace_id"],
                 transaction_id=subject["transaction_id"], report_digest=m20.digest(encoded),
                 reason=conditions["reason"], existing_sessions="unchanged", save_migration="none",
                 external_distribution=False)
    db.execute("INSERT INTO events VALUES(?,?,?,?)", (scope, "stable", event["generation"], m20.encode(event)))
    return {"event": event}
