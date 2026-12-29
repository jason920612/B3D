"""由真實桌面控制項切換工作區、選擇及執行請求，保留可比對的傳輸與互動軌跡。"""
import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game.editor.client import Client
from game.editor.desktop import create_window, dump, PANELS, replace


class Recorder(Client):
    def __init__(self, config):
        self.requests = []
        super().__init__(config)

    def _log(self, record):
        if "request" in record:
            self.requests.append(record["request"])
        super()._log(record)


def wait_for_ui(app, errors, timeout):
    end = time.monotonic()+timeout
    while True:
        app.update()
        if errors:
            raise RuntimeError(errors[-1])
        if not any(d.pending for d in app.docs):
            return
        if time.monotonic() > end:
            raise TimeoutError(app.message.cget("text"))
        time.sleep(.015)


def run_case(app, case, errors, timeout, catalog=False):
    panel = case["panel"]
    op = case["operation"]
    start = time.monotonic()
    app.panel.current(list(PANELS).index(panel))
    app.panel.event_generate("<<ComboboxSelected>>")
    wait_for_ui(app, errors, timeout)
    if app.doc.panel != panel or app.studio.panel != panel:
        raise RuntimeError(f"面板切換失敗 {panel}")
    if not catalog:
        app.query.set(op)
    fallback = not app.registry.exists(op)
    if fallback and not catalog and "case_id" not in case:
        app.all_ops.set(True)
        app.query.set(op)
    if not app.registry.exists(op):
        raise RuntimeError(f"找不到動作 {op}")
    app.registry.selection_set(op)
    app.update()
    app.registry.see(op)
    app.update()
    bounds = app.registry.bbox(op)
    if not bounds or not app.choose_button.winfo_ismapped() or app.registry.selection() != (op,):
        raise RuntimeError(f"動作未在清單中顯示或選取 {op}")
    app.choose_button.invoke()
    app.update()
    if errors:
        raise RuntimeError(errors[-1])
    if (app.operation != op or not app.execute_button.winfo_ismapped()
            or app.execute_button.instate(["disabled"])):
        raise RuntimeError(f"未顯示請求表單 {op}")
    interaction = {"surface":"standalone", "panel":panel, "mapped":bool(app.winfo_ismapped()),
                   "events":["<<ComboboxSelected>>", "registry.selection_set", "choose_button.invoke"],
                   "search_all":fallback, "selected_operation":app.operation, "view_mode":app.studio.mode,
                   "bounds":bounds}
    if catalog:
        return dict(panel=panel, operation=op, selected=True, interaction=interaction)
    app.target.delete(0, "end")
    app.target.insert(0, ",".join(case.get("targets", [])))
    if case.get("base_revision"):
        app.base.insert(0, case["base_revision"])
    replace(app.params, dump(case.get("parameters", {})))
    app.update()
    before = len(app.client.requests)
    app.execute_button.invoke()
    wait_for_ui(app, errors, timeout)
    packets = [req for req in app.client.requests[before:] if req["operation"] == op]
    if len(packets)!=1:
        raise RuntimeError(f"{op} 送出 {len(packets)} 次")
    request = packets[0]
    reply = next(reply for _, action, reply in reversed(app.doc.history)
                 if action == op and reply.get("request_id") == request["request_id"])
    interaction["events"].extend(["target.insert", "params.insert", "execute_button.invoke"])
    interaction.update(view_mode=app.studio.mode, result_tab=app.bottom.tab(app.bottom.select(), "text"),
                       elapsed_ms=round(1000*(time.monotonic()-start),2))
    return dict(panel=panel, operation=op, request=request, response=reply, interaction=interaction)


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--cases", type=Path)
    mode.add_argument("--catalog-mode", action="store_true", help="逐項選取工作區內的動作，不執行表單")
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--world", default="lighthouse")
    parser.add_argument("--branch", default="main")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--timeout", default=300, type=float)
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    init = Client(dict(workspace=str(workspace), branch=args.branch))
    if args.catalog_mode:
        cases = sorted((dict(panel=p, operation=a["operation"]) for a in init.actions for p in a["panels"]),
                       key=lambda case: case["panel"])
    else:
        cases = json.loads(args.cases.read_text(encoding="utf-8-sig"))
    if not isinstance(cases, list) or not cases:
        parser.error("cases 必須為非空陣列")
    if args.catalog_mode:
        config = dict(init.config, targets=[args.world])
    else:
        attach = init.run("game.editor.attach", [args.world], {"panel":cases[0]["panel"]})
        if not attach.get("success"):
            raise RuntimeError(dump(attach))
        config = attach["result"]["config"]
    config.update(surface="standalone", actions=init.actions)
    app = create_window(config, Recorder(config))
    errors, trace = [], []
    app.report_callback_exception = lambda kind, val, tb: errors.append(repr(val))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    def drive(cases):
        for index, case in enumerate(cases):
            errors.clear()
            row = dict(panel=case["panel"], operation=case["operation"])
            if args.catalog_mode:
                row["selected"] = False
            if "case_id" in case:
                row["case_id"] = case["case_id"]
            if "setup" in case:
                row["setup"] = case["setup"]
            try:
                row.update(run_case(app, case, errors, args.timeout, args.catalog_mode))
                if "case_id" in case:
                    from m18_matrix import record
                    record(workspace, case, row)
            except Exception as exc:
                if not args.catalog_mode and "case_id" not in case:
                    raise
                row["driver_error"] = repr(exc)
            trace.append(row)
            if row["operation"] == "game.editor.open" and "driver_error" in row:
                args.out.write_text(dump(trace), encoding="utf-8")
                break
            if index % 10 == 0 or index == len(cases)-1 or ("case_id" not in case and not args.catalog_mode):
                args.out.write_text(dump(trace), encoding="utf-8")
            print(row["panel"], row["operation"], passed(row), flush=True)
    try:
        from m18_live import live
        wait_for_ui(app, errors, args.timeout)
        with live(workspace,cases) as batch:
            drive(batch)
    finally:
        app.close_window() if not any(d.pending for d in app.docs) else app.destroy()
    return int(not all(map(passed, trace)))


def passed(row):
    return "driver_error" not in row and row.get("selected", row.get("response", {}).get("success")) is True


if __name__ == "__main__":
    raise SystemExit(main())

