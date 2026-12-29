"""完整宿主驗收。prepare 建立獨立目錄，limited、rejected、validate、switch、rollback 依序指定該目錄。"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
PARENT = ROOT / ".runtime" / "m19"
SOURCE = "game/src/memory.cpp"
MODULES = ["assets", "physics", "play", "trial"]
SUITE = "lighthouse_layout_v1"
WORLDS = ["harbor", "orchard"]
SEEDS = [7, 11, 19]
LIMITS = dict(max_instances=2, max_ticks_per_case=36000, max_wall_seconds=1800)


def require(condition, detail):
    if not condition:
        raise RuntimeError(detail)


def sha(path):
    return sha256(Path(path).read_bytes()).hexdigest()


class Run:
    def __init__(self, work):
        self.work = work.resolve()
        self.ws = self.work / "ws"
        require(self.work.parent == PARENT.resolve() and self.work.name.startswith("full-")
                and self.ws.resolve() == self.ws, "需要由 prepare 建立的獨立目錄")
        self.trusted = ""

    def save(self, name, value):
        with (self.work / (name + ".json")).open("x", encoding="utf8") as stream:
            json.dump(value, stream, indent=2)

    def read(self, name):
        return json.loads((self.work / (name + ".json")).read_bytes())

    def cli(self, *args, request=None, grant=""):
        env = dict(os.environ, B3D_RESEARCH_TRUSTED_DIGEST=self.trusted, B3D_RESEARCH_GRANTS=grant)
        proc = subprocess.run([sys.executable, "-B", "-m", "b3d", *args, "--json"], cwd=ROOT,
                              input=json.dumps(request).encode() if request else None, env=env,
                              capture_output=True)
        require(proc.stdout, proc.stderr)
        reply = json.loads(proc.stdout)
        with (self.work / "cli.jsonl").open("a", encoding="utf8") as stream:
            print(json.dumps(dict(request=request or list(args), response=reply, grant=grant,
                                  trusted=self.trusted)), file=stream)
        return reply

    def call(self, op, target="baseline", *, error=None, grant="", **params):
        req = dict(protocol="1.0", workspace=str(self.ws), branch="main", request_id=uuid4().hex,
                   operation="game." + op, parameters=params,
                   targets=target if isinstance(target, list) else [target])
        print(op, error or "", flush=True)
        reply = self.cli("execute", "--stdin", request=req, grant=grant)
        if error:
            require(not reply["success"] and reply["error"]["code"] == error, reply.get("error", op))
            return reply["error"]
        require(reply["success"], reply.get("error"))
        return reply["result"]

    def prepare(self):
        init = self.cli("workspace", "init", "m19-full", "--path", str(self.ws))
        require(init["success"], init)
        source = self.call("research.source", paths=[SOURCE])
        row, = source["files"]
        old = "auto result = ledger_->totals;"
        new = old + """
    const auto pages = ledger_->allocations.size();
    // Keep some headroom for pages shared by multiple owners.
    result.holders.reserve(pages + pages / 4);"""
        push = "result.holders.push_back({id, key.first, key.second, allocation.bytes, count});"
        emplace = "result.holders.emplace_back(id, key.first, key.second, allocation.bytes, count);"
        require(source["modules"] == MODULES and row["content"].count(old) == 1
                and row["content"].count(push) == 1 and sha(ROOT / SOURCE) == row["digest"],
                "預設模組或來源已變動")
        body = row["content"].replace(old, new).replace(push, emplace)
        patch = self.call("research.patch", source_digest=source["source_digest"], changes=[
            dict(path=SOURCE, action="replace", old_digest=row["digest"], content=body)])
        self.build(patch, row["digest"])

    def negative(self, mode):
        original = self.read("plan")
        require(self.read("builds")["baseline"]["source_digest"] == original["source_digest"],
                "缺少先前建置的基準")
        self.work = self.work / mode
        self.work.mkdir()
        patch = original
        if mode == "rejected":
            source = self.call("research.source", paths=[SOURCE])
            row, = source["files"]
            old = "key.first, key.second, allocation.bytes"
            require(source["source_digest"] == original["source_digest"] and row["content"].count(old) == 1,
                    "反例需使用原基準的持有者記錄")
            body = row["content"].replace(old, 'key.first, "", allocation.bytes')
            patch = self.call("research.patch", source_digest=source["source_digest"], changes=[
                dict(path=SOURCE, action="replace", old_digest=row["digest"], content=body)])
        self.build(patch, original["read_set"][SOURCE], mode)
        self.validate(mode)

    def build(self, patch, original_digest, mode="normal"):
        hypothesis = ("反例：省略持有者名稱雖能省去字串複製，但會破壞借閱者追蹤" if mode == "rejected" else
                      "按頁數加四分之一共享餘量預留持有者清單，直接建構各項以減少統計時的重配置與移動")
        plan = self.call("research.plan", source_digest=patch["source_digest"], patch_id=patch["patch_id"],
                         hypothesis=hypothesis,
                         counterexamples=["lighthouse_rain_blocked_v1"],
                         suite_id=SUITE, worlds=WORLDS, seeds=SEEDS, gates=dict(pairs=10, profile="memory_stats_v1"),
                         budget=dict(LIMITS, max_cases=1 if mode == "limited" else 100, max_storage_bytes=2**31))
        self.save("plan", plan)
        pid = plan["research_plan_id"]
        self.call("research.build", pid, error="CAPABILITY_UNAVAILABLE")
        self.trusted = patch["candidate_source_digest"]
        candidate = self.call("research.build", pid)
        baseline = self.call("research.inspect")["manifest"]
        require(candidate["source_digest"] == self.trusted and candidate["changed_paths"] == [SOURCE]
                and baseline["source_digest"] == patch["source_digest"]
                and baseline["modules"] == candidate["modules"] == MODULES
                and baseline["sha256"] != candidate["sha256"] and sha(ROOT / SOURCE) == original_digest,
                "建置與預期補丁不符或原始來源已改變")
        self.save("builds", dict(baseline=baseline, candidate=candidate))

    def promote(self, report, grant="promote", error=None):
        return self.call("research.promote", report["build_id"], channel="preview", expected="baseline",
                         validation_id=report["validation_id"], grant=grant, error=error)

    def raw(self, report):
        for path, expected in report["artifacts"].items():
            require(sha(path) == expected, path)
        raw, = [Path(p) for p in report["artifacts"] if Path(p).stem == report["raw_id"]]
        require(raw.resolve() == raw and raw.is_relative_to(self.ws) and sha(raw) == report["raw_digest"], raw)
        return raw

    def validate(self, mode="normal"):
        plan = self.read("plan")
        builds = self.read("builds")
        build = builds["candidate"]
        report = self.call("research.validate", build["build_id"], research_plan_id=plan["research_plan_id"])
        self.save(report["validation_id"], report)
        print(report["verdict"], report["validation_id"], report["gates"].get("reason"), flush=True)
        raw = self.raw(report)
        require(report["source_digest"] == self.trusted and report["build_id"] == build["build_id"]
                and report["baseline"] == "baseline" and report["suite_id"] == SUITE
                and report["eligible"] == (report["verdict"] == "pass"), "驗證來源或資格不符")
        gates = report["gates"]
        if not report["eligible"]:
            rejected = self.promote(report, error="PLAN_EXPIRED")
            self.save("rejected-" + report["validation_id"], rejected)
            if mode == "normal":
                raise RuntimeError(f"候選未取得資格，已確認 preview 拒絕切換。請檢視 {report['validation_id']}.json")
            evidence = json.loads(raw.read_bytes())
            require("performance" not in gates and "performance" not in evidence, gates)
            if mode == "rejected":
                require(report["verdict"] == "fail" and gates["reason"] == "memory_test", gates)
                failure = evidence["impact"]["candidate"]["memory_test"]
                require(evidence["impact"]["baseline"]["memory_test"]["exit_code"] == 0
                        and failure["exit_code"] == 1 and "page lost before reader returned" in failure["stderr"],
                        failure)
            else:
                require(mode == "limited" and plan["budget"]["max_cases"] == 1
                        and report["verdict"] == "inconclusive" and gates.get("reason") == "case_budget", gates)
            return
        require(mode == "normal", "反例不應取得資格")
        require(report["scope"] == "headless_memory" and not gates["missing_domain_tests"], gates)
        for mode in ("single", "dual"):
            stats = gates["performance"][mode]
            require(stats["verdict"] == "pass" and stats["pairs"] == 10 and stats["wrong_observations"] == 0
                    and stats["interval"][1] < .95 and max(stats["peak_ratios"]) <= 1.05, stats)
        cases = json.loads(raw.read_bytes())["cases"]
        expected = [(w, s) for w in WORLDS for s in SEEDS] + [("harbor", 41), ("orchard", 44)]
        require(plan["budget"]["max_cases"] == 100
                and [(c["world_id"], c["seed"]) for c in cases] == expected
                and all(c["matching_states"] and c["matching_decisions"] for c in cases),
                "未通過完整矩陣")
        ids = set()
        for case in cases:
            for mode in ("baseline", "fixed", "closed_loop"):
                trace = case[mode]
                manifest = builds["baseline"] if mode == "baseline" else build
                ids.add(trace["instance_id"])
                require(trace["verdict"] == "pass" and trace["lock"]["binary"] == manifest["sha256"]
                        and trace["lock"]["build_id"] == manifest["build_id"]
                        and trace["initial"]["world_id"] == case["world_id"]
                        and trace["initial"]["seed"] == case["seed"], "矩陣實例與建置不符")
        require(len(ids) == len(cases) * 3, "重複使用矩陣實例")
        self.save("eligible", report)

    def schedule(self, build):
        plans = self.call("trial.plan", WORLDS, channel="preview", suite_id=SUITE, seeds=SEEDS,
                          policy_id="driver_rules_v1", budget=LIMITS)["items"]
        require([m["world_id"] for m in plans] == WORLDS and all(
            m["build_id"] == build["build_id"] and m["sha256"] == build["sha256"]
            and m["seeds"] == SEEDS for m in plans), "試玩建置鎖或案例不符")
        return plans

    def run_trials(self, plans):
        result = self.call("trial.run", [m["trial_plan_id"] for m in plans])
        require(all(t["counts"] == {"pass": len(SEEDS)} for t in result["items"]), result)
        pages = self.call("trial.inspect", [m["trial_id"] for m in plans])["items"]
        snapshots = {}
        for page, plan in zip(pages, plans, strict=True):
            cases = page["cases"]
            require(page["trial_id"] == plan["trial_id"] and page["plan"]["world_lock"] == plan["world_lock"]
                    and [c["seed"] for c in cases] == SEEDS and all(
                        c["result"]["lock"]["binary"] == plan["sha256"]
                        and c["result"]["lock"]["build_id"] == plan["build_id"]
                        and c["result"]["verdict"] == "pass" for c in cases), "執行檔與原試玩鎖不符")
            snapshots[page["trial_id"]] = [c["raw_digest"] for c in cases]
        return snapshots

    def switch(self):
        builds = self.read("builds")
        report = self.read("eligible")
        before = self.schedule(builds["baseline"])
        denied = self.promote(report, grant="", error="PERMISSION_DENIED")
        raw = self.raw(report)
        held = raw.with_suffix(".held")
        require(not held.exists(), held)
        raw.rename(held)
        try:
            missing = self.promote(report, error="PLAN_EXPIRED")
            require(dict(path=str(raw), sha256=report["raw_digest"]) in missing["details"]["missing"], missing)
        finally:
            held.rename(raw)
        event = self.promote(report)
        self.save("promotion", event)
        require(event["previous"] == "baseline" and event["build_id"] == report["build_id"], event)
        after = self.schedule(builds["candidate"])
        pending = self.schedule(builds["candidate"])
        self.save("switch", dict(before=before, after=after, pending=pending, denied=denied, missing=missing,
                                 original=self.run_trials(before), preview=self.run_trials(after)))

    def rollback(self):
        candidate = self.read("promotion")["build_id"]
        args = dict(channel="preview", expected=candidate)
        denied = self.call("research.rollback", error="PERMISSION_DENIED", **args)
        event = self.call("research.rollback", grant="rollback", **args)
        self.save("rollback", dict(denied=denied, event=event))
        require(event["previous"] == candidate and event["build_id"] == "baseline", event)
        data = self.read("switch")
        restored = self.schedule(self.read("builds")["baseline"])
        pending = self.run_trials(data["pending"])
        fresh = self.run_trials(restored)
        require(self.run_trials(data["before"]) == data["original"]
                and self.run_trials(data["after"]) == data["preview"], "舊局結果已改變")
        pairs = []
        for baseline, preview in zip(restored, data["pending"], strict=True):
            comparison = self.call("trial.compare", baseline["trial_id"], candidate_trial_id=preview["trial_id"])
            require(len(comparison["items"]) == len(SEEDS) and all(
                pair["paired"] and pair["first_divergence"] is None and pair["tick_delta"] == 0
                for pair in comparison["items"]), comparison)
            pairs.append(comparison)
        self.save("acceptance", dict(pending=pending, restored=fresh, pairs=pairs, rollback=event,
                                     validation_id=self.read("eligible")["validation_id"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    phases = parser.add_subparsers(dest="phase", required=True)
    phases.add_parser("prepare", help="隔離編譯基準與候選")
    phases.add_parser("limited", help="重用基準以一局預算重建，驗證應為未定").add_argument("work", type=Path)
    phases.add_parser("rejected", help="重用基準重建遺漏持有者姓名的反例，驗證應失敗").add_argument("work", type=Path)
    for phase in ("validate", "switch", "rollback"):
        phases.add_parser(phase).add_argument("work", type=Path)
    args = parser.parse_args()
    if args.phase == "prepare":
        PARENT.mkdir(parents=True, exist_ok=True)
        run = Run(Path(tempfile.mkdtemp(dir=PARENT, prefix="full-")))
        print(run.work, flush=True)
        run.prepare()
    else:
        run = Run(args.work)
        if args.phase in ("limited", "rejected"):
            run.negative(args.phase)
        else:
            run.trusted = run.read("plan")["candidate_source_digest"]
            getattr(run, args.phase)()
    print(args.phase, "OK", run.work)


if __name__ == "__main__":
    main()
