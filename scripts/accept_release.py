"""Windows x64 發行驗收。測試器使用 Python，受測 CLI 僅使用封裝內的執行環境。"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from zipfile import ZipFile

from accept_release_scene import parcels

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
SCENE = "Transit"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class Acceptance:
    def __init__(self, out, stage, run):
        self.out = out
        self.stage = stage
        self.run = run
        self.external = ROOT / ".runtime/blender/blender.exe"
        self.alternate = ROOT / ".runtime/m5/blender/blender.exe"
        self.env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "ComSpec", "OS",
                    "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "SystemDrive",
                    "ProgramData", "ProgramFiles", "ProgramFiles(x86)", "PATHEXT") if k in os.environ}
        self.env["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
        for k in ("TEMP", "TMP", "APPDATA", "LOCALAPPDATA", "USERPROFILE", "BLENDER_USER_RESOURCES"):
            p = self.run / k
            p.mkdir()
            self.env[k] = str(p)
        require(not shutil.which("python.exe", path=self.env["PATH"]), "PATH 中仍有 Python")
        self.report = dict(passed=False, host="Windows x64", independent_host=False,
                           stage=stage, cwd=str(self.run), path=self.env["PATH"], packages={}, reads={})
        self.exe = {}

    def command(self, args, env):
        result = subprocess.run([str(x) for x in args], cwd=self.run, stdin=subprocess.DEVNULL,
                                env=env, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
                                timeout=600)
        out = result.stdout.decode("utf-8-sig", "replace")
        err = result.stderr.decode("utf-8-sig", "replace")
        require(result.returncode == 0, f"{args}: {out[-1800:]} {err[-1200:]}")
        reply = json.loads(out)
        require(reply["success"], reply)
        return reply

    def cli(self, edition, *args, ws=None, external=None):
        env = self.env.copy()
        if edition == "core":
            env["B3D_BLENDER"] = str(external or self.external)
        cmd = [self.exe[edition], *args]
        if ws:
            cmd.extend(["--workspace", ws])
        reply = self.command([*cmd, "--json"], env)
        with (self.out / "requests.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps({"args": list(map(str, cmd)), "request_id": reply["request_id"]},
                                 ensure_ascii=False) + "\n")
        return reply["result"]

    def install(self, edition):
        data = self.report["packages"][edition] = {}
        dest = self.run / ("精簡 CLI" if edition == "core" else "完整 CLI")
        if self.stage:
            package = ROOT / ".runtime/m5/stage" / edition
            shutil.copytree(package, dest)
            exe = dest / "b3d.exe"
        else:
            package = DIST / f"B3D-0.5.0-windows-x64-{edition}.zip"
            setup = DIST / "setup.exe"
            sha = digest(package)
            require(sha == Path(str(package)+".sha256").read_text("utf-8-sig").split()[0].lower(),
                    "ZIP 摘要錯誤")
            data.update(zip=package.name, sha256=sha, bytes=package.stat().st_size)
            with ZipFile(package) as archive:
                names = set(archive.namelist())
                notices = {"NOTICE.md", "notices/components.json", ".runtime/python/LICENSE.txt"}
                full_only = {".runtime/blender/copyright.txt", ".runtime/blender/license/license.md",
                             "notices/sources/blender-4.5.18.tar.xz"}
                require(notices <= names, f"缺授權清單 {notices - names}")
                require(full_only <= names if edition == "full" else full_only.isdisjoint(names),
                        "完整版授權或來源不符")
                data["notices_checked"] = True
            info = self.command([setup, "-Package", package, "-Destination", dest], self.env)
            exe = Path(info["executable"]).resolve()
        require(exe.is_relative_to(dest) and exe.is_file(), "安裝器未回傳可執行檔")
        self.exe[edition] = exe
        check = self.cli(edition, "doctor", "--verify")
        require(check["ok"] and check["edition"] == edition, check)
        require(check["python"]["embedded"] and
                Path(check["python"]["path"]).resolve().is_relative_to(exe.parent), "未使用獨立 Python")
        blender = Path(check["engine"]["path"]).resolve()
        require(blender == self.external if edition == "core" else blender.is_relative_to(exe.parent),
                "引擎來源不符")
        data.update(executable=str(exe), doctor=check)
        print(edition, "installed", flush=True)

    def check(self, label, edition, ws, source, expected_id, original=True, external=None):
        info = self.cli(edition, "scene", "inspect", "--scene", SCENE, ws=ws)
        blend = Path(info["artifacts"]["blend"])
        require(blend.is_relative_to(ws) and digest(blend) == info["sha256"], "原生檔定位失敗")
        if original:
            require(source["sha256"] == info["sha256"] and source["revision"] == info["revision"],
                    "原版本被修改")
        read = self.cli(edition, "api", "get", "--scene", SCENE, "--name", "Parcel",
                        "--field", "dimensions", ws=ws, external=external)
        cube = read["results"][0]
        require(cube["id"] == expected_id and len(cube["value"]) == 3 and
                max(abs(x-1.86) for x in cube["value"]) < 1e-6, cube)
        build = read["source"]["engine"]
        require(build["build_id"] == info["source"]["engine"]["build_id"], "重開時未遵守引擎鎖")
        self.report["reads"][label] = dict(edition=edition, cube=cube, revision=info["revision"],
                                           engine=build, sha256=info["sha256"])
        print(label, build["version"], flush=True)
        return info

    def execute(self):
        for edition in ("core", "full"):
            self.install(edition)
        save(self.out / "report.json", self.report)
        src = self.run / "原始 專案"
        bundle = self.out / "bundle"
        recipe = self.out / "parcels.json"
        save(recipe, parcels())
        self.cli("full", "workspace", "init", "Parcels", "--path", src)
        source = self.cli("full", "scene", "create", "--name", SCENE, "--file", recipe, ws=src)
        cube_id = next(o["id"] for o in source["objects"] if o["name"] == "Parcel")
        shutil.copyfile(source["artifacts"]["blend"], self.out / "parcels.blend")
        shutil.copyfile(source["results"][-1]["path"], self.out / "preview.png")
        self.report["export"] = self.cli("full", "workspace", "export", "--path", bundle, ws=src)
        src.rename(self.run / "已撤下 原始專案")
        for edition in ("full", "core"):
            ws = self.run / ("重開 " + edition)
            self.cli(edition, "workspace", "import", "--path", bundle, ws=ws)
            snapshot = self.check(edition, edition, ws, source, cube_id)
            require(digest(snapshot["results"][-1]["path"]) == digest(self.out / "preview.png"),
                    "封裝預覽未正確搬移")
        save(self.out / "report.json", self.report)
        # 在精簡版接上另一個外接版本，先登記舊版供來源檢查。
        def alternate(*args):
            return self.cli("core", *args, ws=ws, external=self.alternate)
        registration = alternate("engine", "register", "--path", self.external)
        require(registration["build_id"] == source["source"]["engine"]["build_id"], "原版鎖不符")
        plan = self.report["preflight"] = alternate("workspace", "preflight", "--engine", "official")
        require(plan["compatible"] and not plan["missing"] and
                plan["target"]["build_id"] != registration["build_id"], "預檢未識別版本差異")
        copy = self.run / "異版 副本"
        migration = self.report["migration"] = alternate("workspace", "migrate", "--path", copy,
                                                       "--engine", "official")
        require(Path(migration["rollback"]["workspace"]).resolve() == ws, "回退路徑不符")
        moved = self.check("migrated", "core", copy, source, cube_id, False, self.alternate)
        require(moved["source"]["engine"]["build_id"] == plan["target"]["build_id"], "目標版本不符")
        shutil.copyfile(moved["artifacts"]["blend"], self.out / "migrated.blend")
        self.check("rollback", "core", ws, source, cube_id)
        self.report["passed"] = True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", action="store_true", help="驗證 stage，不能替代最終 ZIP 驗收")
    args = parser.parse_args()
    root = ROOT / "demo/m5/release"
    root.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="stage-" if args.stage else "final-", dir=root))
    print(out, flush=True)
    with tempfile.TemporaryDirectory(prefix="B3D 驗收 ") as temp:
        check = Acceptance(out, args.stage, Path(temp))
        try:
            check.execute()
        finally:
            save(out / "report.json", check.report)
    print("PASS", out, flush=True)


if __name__ == "__main__":
    main()
