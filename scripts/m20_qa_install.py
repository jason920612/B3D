"""以本機已核可的封裝重驗 M20 安裝、升級與故障復原，每個平台保留五份報告。

--previous-index 必須來自可信的上一版建置。--migration-index 使用 m20_fault
固定的 graphics/packages/index.json。兩版玩家目錄沿用 m20_probe 解壓結果。
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from m20_fault import INSTALL, PINS, PLATFORM, PLAYER
from m20_preview_report import require, verify_upgrade
from b3d import m20, m20_archive


HERE = Path(__file__).resolve().parent
SHORT = "win" if os.name == "nt" else "linux"
V1, V2 = "island.save.1", "island.save.2"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pin(value):
    if not re.fullmatch("[a-fA-F0-9]{64}", value):
        raise argparse.ArgumentTypeError("需要完整 SHA-256")
    return value.lower()


@dataclass(frozen=True)
class Release:
    index: Path
    rid: str
    digest: str
    player: str
    installer: str

    @property
    def identity(self):
        return self.rid, self.digest


def release(index, expected, version, editor=False):
    raw = index.read_bytes()
    digest = sha(raw)
    require(not expected or digest == expected, f"索引摘要不符 {index}")
    data = json.loads(raw)
    rid = data.pop("release_id")
    require(m20.digest(data) == rid and data["external_distribution"] is False, index)
    binaries = {}
    for product in (("player", "editor") if editor else ("player",)):
        record, = [r for r in data["packages"]
                   if r["product"] == product and r["platform"] == PLATFORM]
        name = record["filename"]
        m20_archive._validate_name(name)
        require("/" not in name, name)
        manifest = m20_archive.verify(index.parent / name, record)
        if product == "player":
            require(manifest["save_format"] == version, f"存檔格式不符 {index}")
        binaries[product] = {f["path"]: f["sha256"] for f in manifest["files"]}
    installer = binaries["player"][INSTALL]
    if editor:
        require(binaries["editor"][INSTALL] == installer, "玩家及編輯器安裝器不一致")
    return Release(index, rid, digest, binaries["player"][PLAYER], installer)


def check_tool(row, digest, fault=False):
    cap = row["capabilities"]
    require(row["sha256"] == digest and cap["platform"] == PLATFORM and
            cap["role"] == "installer" and cap["test_build"] is fault and
            cap["remove_recovery"], "安裝器身分不符")


def check_game(report, old, new, migrating, fault=False):
    games = report["game"]
    # 進度建立、遷移或副本、通關、回退與移除後重開。
    owners = ([old] + [new] * 3 + [old] * 2 if fault else
              [old] + [new] * 7 + [old] * 3 if migrating else
              [old] + [new] * 2 + [old] * 3)
    require(len(games) == len(owners), "玩家啟動次數不符")
    errors = {1: "REVISION_CONFLICT", 2: "INTEGRITY_ERROR", 3: "INTEGRITY_ERROR",
              5: "REVISION_CONFLICT", 8: "REVISION_CONFLICT"} if migrating and not fault else {}
    endpoint = games[-1]["result"]["digest"]
    require(pin(endpoint) == endpoint, "返港摘要格式不符")
    for i, (row, owner) in enumerate(zip(games, owners)):
        require(row["player" if fault else "binary_sha256"] == owner.player and
                row["release_id"] == owner.rid, "玩家或發行身分不符")
        result = row["result"]
        if not i:
            require(row["code"] == 1 and result["saved"] and result["tick"] == 300 and
                    result["policy"]["reason"] == "tick_budget", "舊版進度不符")
        elif i in errors:
            require(row["code"] != 0 and result["error"]["code"] == errors[i], "舊檔拒絕條件不符")
        elif migrating and i == (1 if fault else 4):
            require(row["code"] == 0 and result["source_preserved"], "遷移未保留原檔")
        else:
            require(row["code"] == 0 and result["digest"] == endpoint and result["loaded"] and
                    result["tick"] == 5207 and result["policy"]["status"] == "completed", "續玩不符")
    return endpoint


def check_reply(row, error=None):
    reply = json.loads(row["stdout"])
    require(reply["request_id"] == row["request"]["request_id"], "回覆識別碼不符")
    code = row.get("returncode", row.get("code"))
    if error:
        require(code and reply["error"]["code"] == error, "錯誤類型不符")
        return None
    require(code == 0 and reply["success"] is True, "安裝操作失敗")
    item, = reply["result"]["items"]
    require(all(v["verified"] for v in item["versions"].values()), "版本驗證失敗")
    return item


def check_install(report, old, new, product, migrating):
    check_tool(report, new.installer)
    require(report["installer_source"] == "new" and report["fixture"] is False and
            [(p["release_id"], p["trusted_index_sha256"]) for p in report["index_pair"]]
            == [old.identity, new.identity], "安裝版本組不符")
    calls = report["commands"]
    ops = (["inspect"] + ["update"] * 5 + ["inspect", "update"] * 3 +
           ["inspect", "remove", "rollback", "inspect", "remove", "remove", "inspect"])
    require(len(calls) == len(ops), "安裝操作次數不符")
    errors = {3: "IDEMPOTENCY_CONFLICT", 4: "REVISION_CONFLICT", 5: "RESOURCE_EXHAUSTED",
              7: "PERMISSION_DENIED", 9: "PERMISSION_DENIED", 13: "REVISION_CONFLICT",
              16: "PERMISSION_DENIED"}
    for i, (row, op) in enumerate(zip(calls, ops)):
        req = row["request"]
        require(row["crash"] is None and req["operation"] == "game.install." + op,
                "安裝操作順序不符")
        result = check_reply(row, errors.get(i))
        if i in (1, 2, 11):
            target = new if i == 11 else old
            p = req["parameters"]
            require((p["product"], p["platform"], p["release_id"], p["trusted_index_sha256"])
                    == (product, PLATFORM, *target.identity), "安裝來源不符")
        if op == "inspect":
            expected = None if i == 0 else new.rid if i == 12 else old.rid
            require(result["current"] == expected, "生效版本不符")
    original, advanced = report["save_digests"]
    require(original != advanced and all(row["save"] == original for row in calls[2:]),
            "玩家進度遭改寫")
    if product == "editor":
        return None
    endpoint = check_game(report, old, new, migrating)
    progress = report["migration" if migrating else "same_format"]
    require(report["save_formats"] == [V1 if migrating else V2, V2] and
            progress["before"] == original and progress["tick"] == 300 and progress["stage"] == "equipped"
            and progress["new_tick"] == 5207 and progress["new_stage"] == "completed", "存檔進度不符")
    if migrating:
        require((progress["source_format"], progress["destination_format"]) == (V1, V2), "遷移版本不符")
    else:
        require(progress["copy"] == original and report["endpoints"]["old_reads_new"] == endpoint,
                "同格式回退失敗")
    require(all(report["endpoints"][key] == endpoint for key in
                ("upgraded", "rolled_back", "after_removal")), "安裝後終態不一致")
    return endpoint


def check_fault(report, old, new, tool_pin):
    injected = bool(tool_pin)
    check_tool(report["package"], new.installer)
    if injected:
        check_tool(report["fault"], tool_pin, True)
    require(report["platform"] == PLATFORM and report["injected"] is injected and
            report["installer_source"] == "candidate" and report["physical_removal"] is True and
            report["pins"] == {"graphics": old.digest, "candidate": new.digest} and
            [(p["release_id"], p["trusted_index_sha256"]) for p in report["packages"]]
            == [old.identity, new.identity], "故障組版本不符")
    errors = {"index-mismatch": "PERMISSION_DENIED", "missing-player": "PERMISSION_DENIED",
              "same-size-corruption": "PERMISSION_DENIED", "capacity-zero": "RESOURCE_EXHAUSTED",
              "capacity-minus-one": "RESOURCE_EXHAUSTED", "synthetic-probe-failure": "EXECUTION_FAILED"}
    cuts = set()
    refusals = {"moved-root", "user-save", "open-file", "running", "replacement", "edited"}
    if injected:
        cuts = {"update-copying"} | {f"{op}-{when}_switch" for op in ("update", "rollback", "remove")
                                    for when in ("before", "after")}
        errors["key-conflict"] = "IDEMPOTENCY_CONFLICT"
        require(all(report["refused"][label] for label in refusals), "移除保護不完整")
    calls = report["commands"]
    labels = ["first", "initial-state"]
    for case in ("index-mismatch", "missing-player", "same-size-corruption",
                 "capacity-zero", "capacity-minus-one"):
        labels.extend([case, case + "-preserved"])
    labels.extend(["synthetic-probe-failure", "failed-probe-preserved"])
    for op in ("update", "rollback", "remove"):
        for point in ("copying", "before_switch", "after_switch"):
            case = op + "-" + point
            if case in cuts:
                labels.extend([case, case + "-restart"])
        if injected and op == "remove":
            labels.extend(["moved-root", "key-conflict", "user-save", "open-file",
                           "running", "replacement", "edited"])
        labels.extend([op + "-retry", op + "-repeat", op + "-verified"])
    require([row["label"] for row in calls] == labels, "故障案例不完整")
    for row in calls:
        name = row["label"]
        if name in cuts:
            require(row["code"] == 91 and row["tool"] == "fault" and
                    name == row["request"]["operation"].split(".")[-1] + "-" + row["crash"] and
                    (row["before"] != row["after"]) == name.endswith("-after_switch"), name)
        else:
            require(row["tool"] == "package" and row["crash"] is None, name)
            check_reply(row, errors.get(name))
    checks = report["checks"]
    require([r["label"] for r in checks] ==
            [c["label"] for c in calls if c["request"]["operation"] == "game.install.inspect"] and
            checks[-1]["label"] == "remove-verified" and checks[-1]["current"] == old.rid and
            len(report["save_sha256"]) == 2 and checks[-1]["saves"] == report["save_sha256"],
            "復原或保留進度不完整")
    endpoint = check_game(report, old, new, True, fault=True)
    require(report["endpoint"] == endpoint, "故障組終態不符")
    return endpoint


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--verify-only", action="store_true", help="驗證全部五份既有報告，不啟動測試")
    for option in ("previous-index", "migration-index", "fault-tool"):
        parser.add_argument("--" + option, type=Path, required=True)
    for option in ("index-sha256", "fault-sha256"):
        parser.add_argument("--" + option, type=pin, required=True)
    args = parser.parse_args()
    base = args.candidate.resolve(strict=True)
    migration = args.migration_index.resolve(strict=True)
    require(migration.parts[-3:] == ("graphics", "packages", "index.json"), "需要 graphics 原始索引")
    tool = args.fault_tool.read_bytes()
    require(sha(tool) == args.fault_sha256, "故障工具摘要不符")
    new = release(base / "packages/index.json", args.index_sha256, V2, editor=True)
    previous = release(args.previous_index.resolve(strict=True), None, V2)
    old = release(migration, PINS["graphics"], V1, editor=True)
    require(len({old.rid, previous.rid, new.rid}) == 3, "升級來源與目標必須互異")
    cases = {
        f"install-editor-{SHORT}.json": (old, "editor"),
        f"install-player-{SHORT}.json": (old, "player"),
        f"install-previous-player-{SHORT}.json": (previous, "player"),
        f"fault-{SHORT}-basic.json": (old, None),
        f"fault-{SHORT}.json": (old, args.fault_sha256),
    }
    reports, endpoints = {}, set()

    def accept(name, raw):
        src, kind = cases[name]
        data = json.loads(raw)
        require(data["passed"] is True, name)
        if name.startswith("install-"):
            result = check_install(data, src, new, kind, src == old)
        else:
            result = check_fault(data, src, new, kind)
        if result:
            endpoints.add(result)
            require(len(endpoints) == 1, "各組返港摘要不符")
        reports[name] = data

    # 先驗全部已存在報告，任何缺件或失敗都不得覆寫或以重新執行掩蓋。
    for name in cases:
        path = base / name
        if os.path.lexists(path):
            m20_archive._reject_link(path)
            accept(name, path.read_bytes())
            print("verified", name, flush=True)

    pending = [name for name in cases if name not in reports]
    require(not args.verify_only or not pending, f"缺少報告 {pending}")
    if pending:
        with tempfile.TemporaryDirectory(prefix="m20-qa-install-") as work:
            run_missing(Path(work), tool, cases, pending, migration, new, base, accept)

    endpoint, = endpoints
    verify_upgrade(reports.__getitem__, PLATFORM.split("-")[0], SHORT, new.installer,
                   new.identity, previous.identity, endpoint)
    print(json.dumps(dict(release_id=new.rid, platform=PLATFORM, endpoint=endpoint,
                          reports={name: sha((base / name).read_bytes()) for name in reports})))


def run_missing(scratch, tool, cases, pending, migration, new, base, accept):
    fault = scratch / INSTALL
    fault.write_bytes(tool)
    fault.chmod(0o700)

    def run(name):
        src, kind = cases[name]
        if name.startswith("install-"):
            cmd = [HERE / "m20_install_check.py", "--pair", src.index, new.index,
                   "--index-sha256", src.digest, new.digest, "--use-new-installer", "--product", kind]
        else:
            cmd = [HERE / "m20_fault.py", "--base", migration.parents[2],
                   "--new-index", new.index, "--new-index-sha256", new.digest]
            if kind:
                cmd.extend(["--fault-installer", fault])
        subprocess.run([sys.executable, "-B", *cmd, "--report", scratch / name], check=True)
        return (scratch / name).read_bytes()

    # Windows 編輯器會逐檔核對內附的 Python/Tk，與玩家互不共用安裝根。
    with ThreadPoolExecutor(max_workers=2) as workers:
        for name, raw in zip(pending, workers.map(run, pending)):
            accept(name, raw)
            with (base / name).open("xb") as out:
                out.write(raw)


if __name__ == "__main__":
    main()
