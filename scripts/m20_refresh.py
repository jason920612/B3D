"""更新玩家及編輯器，可選擇同時替換兩平台的獨立伺服器和客戶端。"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d.m20 import player_backends, player_shaders


def installer_input(key, options):
    directory, expected = options
    root = Path(directory)
    cache = (root/"CMakeCache.txt").read_text(encoding="utf8").splitlines()
    if "B3D_INSTALL_FAULT_TEST:BOOL=OFF" not in cache or "CMAKE_BUILD_TYPE:STRING=Release" not in cache:
        raise ValueError(f"{key}: expected Release installer with fault injection disabled")
    path = root/("b3d-install.exe" if key=="windows" else "b3d-install")
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected.lower():
        raise ValueError(f"{key}: installer digest mismatch")
    return path


def editor_network(editor, network, host, suffix):
    from m20_native_support import authority_fingerprint, check, digest
    modules = set((editor/"b3d-modules.txt").read_text(encoding="utf8").splitlines())
    check({"network","world"}.issubset(modules), "editor requires network and world modules")
    check(authority_fingerprint(editor) == authority_fingerprint(network), "editor and server build mismatch")
    name = "b3d-server"+suffix
    shutil.copyfile(network/name, host/name)
    check(digest(host/name) == digest(network/name), "embedded authority mismatch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous",type=Path,required=True,help="舊版已驗證的兩平台輸入根")
    parser.add_argument("--editor-source",type=Path,default=ROOT,help="編輯器 CLI 與範例的來源快照")
    parser.add_argument("--editor-network",action="store_true",help="嵌入與專服產品同版的本機連線宿主")
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--windows",type=Path,required=True)
    parser.add_argument("--linux",type=Path,required=True)
    for key in ("windows", "linux"):
        parser.add_argument("--"+key+"-installer", nargs=2, metavar=("BUILD_DIR","SHA256"),
                            help="正式安裝工具獨立建置目錄及已驗證的執行檔 SHA-256")
        parser.add_argument("--"+key+"-network", type=Path,
                            help="同版 b3d-server、b3d-client 及實測 handshake.json 的目錄")
    args = parser.parse_args()
    if args.editor_network and not (args.windows_network and args.linux_network):
        parser.error("編輯器串流需要兩平台獨立重編的專服。")
    if bool(args.windows_installer) != bool(args.linux_installer):
        parser.error("更新安裝器必須同時指定兩平台的正式建置及摘要。")
    installers = {key: installer_input(key, getattr(args, key+"_installer"))
                  for key in ("windows","linux")} if args.windows_installer else {}
    if bool(args.windows_network) != bool(args.linux_network):
        parser.error("更新連線組必須同時提供兩平台的產物。")
    if args.windows_network:
        handshakes = [json.loads((d/"handshake.json").read_bytes())
                      for d in (args.windows_network, args.linux_network)]
        if handshakes[0] != handshakes[1] or set(handshakes[0]) != {
                "network_version", "schema_digest", "action_digest",
                "simulation_digest", "physics_profile", "tick_rate"}:
            parser.error("兩平台的連線握手不同或欄位不完整。")
    if args.output.exists():
        parser.error("輸出目錄已存在，請指定新目錄。")
    args.output.mkdir(parents=True)
    records = {}
    for key, source, suffix, plugin in (
            ("windows",args.windows,".exe",".dll"),("linux",args.linux,"",".so")):
        old = args.previous/key
        dest = args.output/key
        dest.mkdir()
        network = getattr(args, key+"_network") or old
        for name in ("b3d-server"+suffix,"b3d-client"+suffix,"handshake.json"):
            shutil.copyfile(network/name,dest/name)
        tool = "b3d-install"+suffix
        shutil.copyfile(installers.get(key, old/tool), dest/tool)
        tool_hash = hashlib.sha256((dest/tool).read_bytes()).hexdigest()
        if installers and tool_hash != getattr(args, key+"_installer")[1].lower():
            raise ValueError(f"{key}: installer changed during copy")
        shutil.copytree(old/"sdk-dist",dest/"sdk-dist")
        for name in ("b3d-island"+suffix,"CMakeCache.txt","b3d-modules.txt"):
            shutil.copyfile(source/name,dest/name)
        if (source/"b3d-save-format.txt").is_file():
            shutil.copyfile(source/"b3d-save-format.txt",dest/"b3d-save-format.txt")
        backends = player_backends(source, key+"-x64")
        if (source/"b3d-player-backends.txt").is_file():
            shutil.copyfile(source/"b3d-player-backends.txt", dest/"b3d-player-backends.txt")
        for name in player_shaders(backends):
            (dest/name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source/name, dest/name)
        editor = dest/"editor-dist"
        editor.mkdir()
        if suffix:
            shutil.copytree(old/"editor-dist/python",editor/"python")
            shutil.copyfile(source/"b3d-editor.exe",editor/"b3d-editor.exe")
        else:
            shutil.copyfile(old/"editor-dist/b3d-editor",editor/"b3d-editor")
        for folder in ("b3d","game/editor"):
            for path in (args.editor_source/folder).rglob("*"):
                if path.suffix not in (".py",".gltf"):
                    continue
                output = editor/path.relative_to(args.editor_source)
                output.parent.mkdir(exist_ok=True,parents=True)
                shutil.copyfile(path,output)
        host = editor/".runtime/game/build"
        host.mkdir(parents=True)
        if args.editor_network:
            editor_network(source, network, host, suffix)
        shutil.copyfile(source/("b3d-game"+suffix),host/"b3d-game.exe")
        for name in ("b3d-island"+suffix,"b3d_counter_v1"+plugin,"b3d_counter_v2"+plugin,
                     "lua-LICENSE.MIT","nlohmann-json-LICENSE.MIT"):
            shutil.copyfile(source/name,host/name)
        if suffix:
            shutil.copytree(source/"shaders",host/"shaders",ignore=shutil.ignore_patterns("*.pdb","*.d"))
        elif (dest/"shaders").is_dir():
            shutil.copytree(dest/"shaders", host/"shaders")
        records[key] = {name:hashlib.sha256((host/name).read_bytes()).hexdigest()
                        for name in ("b3d-game.exe","b3d-island"+suffix)}
        records[key]["modules"] = (dest/"b3d-modules.txt").read_text().splitlines()
        records[key]["backends"] = backends
        records[key]["installer_sha256"] = tool_hash
        records[key]["network"] = {name:hashlib.sha256((dest/name).read_bytes()).hexdigest()
                                   for name in ("b3d-server"+suffix,"b3d-client"+suffix,"handshake.json")}
    (args.output/"inputs.json").write_text(json.dumps(dict(argv=sys.argv,records=records),indent=2),encoding="utf8")
    print(records)


if __name__=="__main__":
    main()
