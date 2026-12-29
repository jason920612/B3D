"""用 Windows 發行包的逐檔相同副本驗收跨世界提案、連線來源與移交冪等鍵。"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import traceback

SCRIPT = Path(__file__).resolve()
ROOT = SCRIPT.parents[1]
sys.path.insert(0, str(SCRIPT.parent))
sys.dont_write_bytecode = True
from m18_matrix import Batch, WORLD, SURFACES, call, result, load, write

OTHER = "offscreen"
HIDDEN = getattr(subprocess,"CREATE_NO_WINDOW",0)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def build(ctx):
    sample = dict(format="gltf",path=str(ctx.root/"game/editor/sample.gltf"))
    ctx.seed("game.asset.import",[WORLD],sample)
    base = ctx.seed("game.asset.import",[OTHER],sample)["items"][0]["revision"]
    params = {"changes":[dict(world_id=OTHER,resource_id="door",field="position",
                              layer="override",value=[.25,-1.9,.07])]}
    ctx.add("game.editor.plan",[OTHER],params,base=base,panel="project")
    # 同一個面板再畫一次，過去會因提案指向未載入的世界而在繪製階段拋出 KeyError。
    ctx.add("game.editor.scene",[OTHER],{},panel="project")
    from m18_set_transfer import SOURCE, DESTINATION, TARGETS
    ctx.add("game.net.leave",[SOURCE],dict(caller="alice",connection_id="$setup.alice.items.0.connection_id"),
            read=("game.net.inspect",[SOURCE],dict(fields=["state","connections"])))
    ctx.add("game.net.transfer",[SOURCE],dict(player_id="alice",phase="commit",
            destination_instance_id=DESTINATION),read=("game.net.inspect",TARGETS,
            dict(transfer_id="$result.items.0.transfer_id",fields=["state","transfer","connections"])))
    ctx.add("game.net.stop",TARGETS,dict(drain_ticks=1))


def compare(case, response, reading):
    if case["operation"].startswith("game.net."):
        from m18_set_transfer import compare as network
        return network(case,response,reading)
    item, = response["items"]
    require(item["scene_id"] == OTHER,"未命中另一個世界")
    if case["operation"] == "game.editor.plan":
        require(item["base_revision"] == case["base_revision"] and item["changes"] == [
            dict(entity_id="door",field="position",value=[.25,-1.9,.07])],"提案基準或門位移不符")
    return response,reading


def in_blender():
    import bpy
    from m18_blender_cases import probe
    out = Path(sys.argv[sys.argv.index("--")+1]).parent
    kit = out.parent/"kit"
    studio = bpy.app.driver_namespace["b3d_m18"]
    require(set(studio.worlds) == set(studio.sources) == {WORLD}, "視口應只載入燈塔")
    require(Path(sys.modules["client"].__file__).resolve() == kit/"game/editor/client.py","未載入原封用戶端")
    require(Path(studio.client.config["python"]) == kit/"python/python.exe","未指向編輯器所附 Python")
    write(out/"worlds.json",dict(loaded=list(studio.worlds),proposal=OTHER))
    probe(out)


def isolated_ui(folder, expected):
    from m18_set_open import assert_desktop
    require(assert_desktop()==expected,"未進入指定的隔離桌面")
    out = folder.parent
    kit = out/"kit"
    sys.path.insert(0,str(kit))
    if folder.name=="desktop-probe":
        from game.editor import client, desktop
        import m18_desktop_cases
        require(Path(client.__file__).resolve()==kit/"game/editor/client.py"
                and Path(desktop.__file__).resolve()==kit/"game/editor/desktop.py"
                and m18_desktop_cases.Client is client.Client,"Tk 未載入原封編輯器")
        sys.argv = [str(SCRIPT),"--workspace",str(out/"standalone"),"--world",WORLD,
                    "--cases",str(out/"standalone-cases.json"),"--out",str(out/"standalone.json")]
        require(m18_desktop_cases.main()==0,"Tk 操作失敗")
        return
    require(folder.name=="probe","不明的驗收桌面")
    config = load(folder/"config.json")
    env = {k:v for k,v in os.environ.items() if not k.startswith(("BLENDER_","PYTHON"))}
    env.update(BLENDER_USER_RESOURCES=str(folder/"prefs"),TEMP=str(folder),TMP=str(folder),
               PYTHONDONTWRITEBYTECODE="1",PYTHONUTF8="1")
    args = [config["blender"],"--factory-startup","--disable-autoexec","--threads","2",
            "--window-geometry","0","0","980","700","--python-exit-code","1",
            "--python-expr","import sys; sys.dont_write_bytecode=True",
            "--python",str(kit/"game/editor/blender.py"),"--python",str(SCRIPT),
            "--",str(folder/"config.json")]
    log = folder/"blender.log"
    with log.open("xb") as stream:
        subprocess.run(args,cwd=folder,env=env,stdout=stream,stderr=stream,check=True,timeout=150)
    require(not (folder/"probe-error.txt").exists() and b"Traceback" not in log.read_bytes(),
            "Blender 繪製或執行失敗")


def exercise(out, surface, cases, blender):
    from collab_demo import isolated
    from m18_harbor_transfer import prepare, cleanup
    from m18_live import bind
    from m18_matrix import execute
    workspace = out/surface
    server = out/"server/b3d-server.exe"
    if surface=="blender":
        config = result(call(workspace,"game.editor.attach",[WORLD],{"panel":"project"}))["config"]
        folder = out/"probe"
        folder.mkdir()
        config.update(blender=str(blender),surface="blender",journal=str(folder),ready=str(folder/"ready"))
        write(folder/"config.json",config)
    if surface=="standalone":
        folder = out/"desktop-probe"
        folder.mkdir()
    packets = prepare(workspace,server)
    try:
        batch = [bind(case,packets) for case in cases]
        if surface=="cli":
            execute(out,"harbor",batch)
        else:
            path = folder/"cases.json" if surface=="blender" else out/"standalone-cases.json"
            write(path,batch)
            isolated(folder,SCRIPT,timeout=175)
    finally:
        cleanup(workspace,server)
    from b3d.game import data_root
    require(not (data_root(workspace,"main")/"network/endpoint.json").exists(),"未排空私人專服")


def check_evidence(out):
    from b3d.game import data_root
    from m18_verify import compare as verify
    verify(out,"harbor")
    blender = load(out/"probe/trace.json")
    require(blender["windows"]>0 and blender["background"] is False,"缺少 Blender 互動視窗")
    checks = {}
    for surface, rows in zip(SURFACES,[load(out/"cli.json"),load(out/"standalone.json"),blender["cases"]]):
        plan, scene, leave, transfer, stop = rows
        require(result(plan)["items"][0]["base_revision"] == result(scene)["items"][0]["revision"],
                "提案意外改變了基準")
        key = transfer["request"]["options"]["idempotency_key"]
        require(key and key == transfer["request"]["request_id"]
                and sha256(key.encode()).hexdigest()==result(transfer)["items"][0]["transfer_id"],
                "移交識別碼與該入口的冪等鍵不符")
        if surface=="blender":
            for row in (plan,scene):
                interaction = row["interaction"]
                require(interaction["selected_operation"]==row["operation"]
                        and row["operation"] in interaction["buttons"],"提案後表單未繪製")
        require(all(result(r["reading"]) for r in rows),"缺少有效讀回")
        checks[surface] = dict(actions=len(rows),reopened=len(rows),
                               transfer_key_verified=True,shutdown=result(stop)["shutdown"])
    # 在另一份副本中改動準備封包，產品必須能偵測到連線引用已不再成立。
    broken = out/"negative"
    shutil.copytree(out/"baseline",broken,ignore=shutil.ignore_patterns("*.lock"))
    path = data_root(broken,"main")/"editor/evidence/cli-harbor-002.json"
    bad = load(path)
    result(bad["setup"]["alice"])["items"][0]["connection_id"] = "unrelated"
    write(path,bad)
    view = result(call(broken,"game.editor.parity",[WORLD],{"panels":["play"]}))["items"][0]
    reasons = [i["reason"] for i in view["issues"] if i["operation"]=="game.net.leave"]
    require("game.net.leave" not in view["passed"] and "setup_reference_mismatch" in reasons
            and "game.net.transfer" in view["passed"],"無法獨立識別錯誤來源")
    return dict(surfaces=checks,blender=blender["version"],worlds=load(out/"probe/worlds.json"),
                negative_control=reasons,catalog=load(out/"lock.json"),cases=load(out/"report.json")["cases"])


def bundled(out, blender):
    kit = out/"kit"
    require(Path(sys.executable).resolve()==kit/"python/python.exe" and __debug__,"未使用編輯器 Python")
    sys.path.insert(0,str(kit))
    from b3d import game
    from game.editor import actions, parity
    for mod in (game,actions,parity):
        require(Path(mod.__file__).resolve().is_relative_to(kit),"驗收不得從專案來源載入產品")
    ctx = Batch(out,"harbor",kit/".runtime/game/build",blender)
    build(ctx)
    write(out/"cases.json",ctx.cases)
    write(out/"skipped.json",{})
    data = subprocess.check_output([kit/"b3d-editor.exe","capabilities","--json"],cwd=kit,timeout=45)
    capabilities = json.loads(data)
    cli = result(call(ctx.path,"game.editor.actions",[],{}))
    require(cli["items"]==capabilities["items"]==load(out/"actions.json")
            and cli["digest"]==capabilities["digest"]==ctx.lock["catalog"],"原生啟動器與 CLI 目錄不同")
    for surface in SURFACES:
        shutil.copytree(ctx.path,out/surface,ignore=shutil.ignore_patterns("*.lock"))
        exercise(out,surface,ctx.cases,blender)
    report = check_evidence(out)
    report.update(registered_operations=len(cli["items"]),python=sys.version.split()[0])
    write(out/"regression.json",report)


def check_build(base, snap):
    build_dir = base.with_name(base.name+"-build")
    raw = (build_dir/"snapshot.json").read_bytes()
    digest = sha256(raw).hexdigest()
    require(digest==load(build_dir/"profile.json")["snapshot_sha256"],"建置快照與設定不符")
    files = json.loads(raw)
    installed = base/snap["packages"]["editor"]["expanded"]
    checked = {}
    for path in sorted((installed/"game/editor").glob("*.py")):
        key = path.relative_to(installed).as_posix()
        checked[key] = sha256(path.read_bytes()).hexdigest()
        require(checked[key]==files[key]==sha256((build_dir/"source"/key).read_bytes()).hexdigest(),
                "封裝內容與建置來源不符 "+key)
    require(set(snap["sources"]).issubset(checked),"封裝缺少必要來源")
    return dict(snapshot_sha256=digest,editor_python_files=len(checked))


def main():
    sys.path.append(str(ROOT))
    from m18_harbor_snapshot import tree,verify
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base",type=lambda p:Path(p).resolve(strict=True))
    parser.add_argument("out",type=lambda p:Path(p).resolve())
    parser.add_argument("--blender",type=Path,default=ROOT/".runtime/blender/blender.exe")
    args = parser.parse_args()
    out = args.out
    require(out.parent==ROOT/".runtime/m18" and out.name.startswith("hl"),"需要新的私人 hl* 輸出目錄")
    snap = verify(args.base)
    require(snap["source_match"],"封版編輯器來源摘要不符")
    build_info = check_build(args.base,snap)
    out.mkdir(exist_ok=False)
    release = args.base/"離線 測試/windows-x64"
    folders = {"editor":"kit","server":"server"}
    expected = {}
    for name, dest in folders.items():
        expected[name] = tree(release/name)
        require(expected[name]==snap["packages"][name]["tree_sha256"],"展開副本已變更")
        shutil.copytree(release/name,out/dest)
        require(tree(out/dest)==expected[name],"原封副本內容不同")
    python = out/"kit/python/python.exe"
    env = {k:v for k,v in os.environ.items() if not k.startswith(("PYTHON","B3D_"))}
    env.update(PYTHONDONTWRITEBYTECODE="1",PYTHONUTF8="1",B3D_M18_PYTHON=str(python))
    write(out/"before.json",dict(snapshot=snap,trees=expected))
    try:
        subprocess.run([python,"-B","-X","utf8",SCRIPT,"--bundled",out,args.blender.resolve(strict=True)],
                       cwd=out/"kit",env=env,check=True,timeout=600)
    finally:
        for name,dest in folders.items():
            require(tree(out/dest)==tree(release/name)==expected[name],"啟動前後檔案快照不一致")
    require(verify(args.base)==snap and check_build(args.base,snap)==build_info,
            "發行包索引或來源摘要已變更")
    proof = dict(snapshot=snap,build=build_info,trees=expected,unchanged=True,**load(out/"regression.json"))
    write(out/"harborlight.json",proof)
    print(json.dumps(proof["surfaces"]))


if __name__ == "__main__":
    if "bpy" in sys.modules:
        in_blender()
    elif len(sys.argv)==3 and sys.argv[2].startswith("B3D_A04_"):
        folder = Path(sys.argv[1]).resolve(strict=True)
        try:
            isolated_ui(folder,sys.argv[2])
        except Exception:
            (folder/"error.txt").write_text(traceback.format_exc(),encoding="utf8")
            raise
    elif len(sys.argv)==4 and sys.argv[1]=="--bundled":
        bundled(Path(sys.argv[2]).resolve(strict=True),Path(sys.argv[3]))
    else:
        main()
