# Jetty　從任意工作目錄操作編輯器的創作 CLI

解壓後保留 `b3d.exe`（Linux 為 `b3d`）與旁邊的 `editor/`。將這個啟動器的絕對路徑交給任意可執行本機程式的 AI。查詢、建工作空間及提交 JSON 都不必開啟視窗或取得 Git 工作樹。若只想用圖形介面，請直接開啟 `editor/` 內的 `b3d-editor`。

Windows x64 使用內附的 `editor/python/python.exe`。Linux x64 使用系統的 `python3`，需要 Python 3.11 以上及支援 `env -S` 的環境，請保留解壓檔的執行權限。這兩個入口都採用相同的 [B3D 操作協議](../COMMAND_PROTOCOL.md)。可執行的功能仍取決於套件、設備及工作空間。需要 Blender 的操作仍須另行設定。

## 快速使用

以下以當前目錄下名為 `Jetty` 的解壓目錄示範。請依實際位置修改第一行，並使用尚未存在的工作空間路徑。Windows 使用 PowerShell 7。

```powershell
$b3d = (Resolve-Path './Jetty/b3d.exe').Path
& $b3d capabilities --json
& $b3d schema game.crowd.steer --json
& $b3d workspace init '海港' --workspace '海港 專案' --json
if ($LASTEXITCODE) { throw 'Workspace creation failed' }
'{"protocol":"1.0","request_id":"worlds-1","operation":"world.list","workspace":"海港 專案","parameters":{}}' | & $b3d execute --stdin --json
```

Linux 使用 Bash。

```bash
b3d="$(realpath ./Jetty/b3d)"
"$b3d" capabilities --json
"$b3d" schema game.crowd.steer --json
"$b3d" workspace init '海港' --workspace '海港 專案' --json || exit 1
printf '%s\n' '{"protocol":"1.0","request_id":"worlds-1","operation":"world.list","workspace":"海港 專案","parameters":{}}' | "$b3d" execute --stdin --json
```

程式呼叫可直接傳入 `[啟動器絕對路徑, "execute", "--stream"]`。在標準輸入逐行寫入 UTF-8 JSON，依回覆的 `request_id` 配對。結束時關閉輸入並取得結束碼。工作空間、請求檔和相對素材路徑均以呼叫端工作目錄為基準，請勿將使用者的參數串接為 shell 指令。

## 重建與複驗

從含有 [build.py](../../scripts/jetty_cli/build.py) 的倉庫根目錄操作。請將以下的 `Jetty` 換成包含 `editor/` 的目錄。建立時不覆蓋已有入口，已解壓完整產品時請只執行 `--verify` 與 [check.py](../../scripts/jetty_cli/check.py)。Windows 需要 Visual Studio 2022 x64 C++ 工具及 Windows SDK。

```powershell
. ./scripts/build_m6.ps1 -EnvironmentOnly
python -I -B scripts/jetty_cli/build.py ./Jetty
python -I -B scripts/jetty_cli/build.py ./Jetty --verify
python -I -B scripts/jetty_cli/check.py ./Jetty/b3d.exe
```

```bash
python3 -I -B scripts/jetty_cli/build.py ./Jetty
python3 -I -B scripts/jetty_cli/build.py ./Jetty --verify
python3 -I -B scripts/jetty_cli/check.py ./Jetty/b3d
```

工具只建置並比對入口本身。Windows 以 MSVC 編譯[原生啟動器](../../scripts/jetty_cli/main.cpp)，用 `CreateProcessW` 啟動內附 Python，Linux 直接執行[同一份啟動程式](../../scripts/jetty_cli/entry.py)。兩者均使用 Python 隔離模式，保留目前目錄和標準輸入、輸出。Linux 須從可信的系統 PATH 取得 Python。產品首次執行前，請另行核對整包來源與摘要。

| 平台 | 檔案 | 位元組 | 本機重建 SHA-256 |
|---|---|---:|---|
| Windows x64 | `b3d.exe` | 163,840 | `167a3fd92dbfbb7f3efd18ff8248e447017c657aa3f828302aa76122646942b6` |
| Linux x64 | `b3d` | 573 | `b4c8143ca36b0d21a7daa1e76d2defc977645ad139dc4ac4abcfb6eb3766cec6` |

## 已驗收的操作

Windows x64 與同機 WSL2 Ubuntu x64 均在臨時工作目錄啟動另一處的 Jetty。呼叫端放有同名 `b3d.py`，入口仍使用產品內的創作 CLI。兩端均保留工作空間名稱中的中文、雙引號、空格、`&` 和非 BMP 字元，並在呼叫端建立相對路徑指定的工作空間。另以 `game.crowd.steer` 查詢確認有 `steer_module_sha256` 欄位。

| 輸入 | 可觀察結果 | 結束碼 |
|---|---|---|
| `execute --stdin` 讀取 `world.list` | 與直接呼叫所得結果相同，保留請求 ID | 0 |
| `execute --stdin` 讀取未完成的 JSON | `INVALID_ARGUMENT` | 2 |
| `execute --stream` 第一行錯誤，第二行為合法的 `world.list` | 回報第一行錯誤，第二行仍讀回相同工作空間 | 8 |

此項檢查只涵蓋創作 CLI 入口與資料傳遞，未操作 Blender 或視窗，也未驗證獨立機器上的安裝。
