# Jetty　用同一份編輯器操作多個世界

把[入門範例](../../examples/jetty/START.md)和本機解壓目錄交給能呼叫 CLI 的 AI。程式可從任意目錄送出一筆多世界請求，也可連續送入多行 JSON。每個回應都有請求識別碼。需要視窗時，可另開同一目錄的編輯器。創作操作不要求模型服務，只有使用 Blender 的功能才需要配置 Blender。

## 選擇入口

| 用途 | Windows x64 | Linux x64 |
|---|---|---|
| 查詢創作命令 | `.\b3d.exe capabilities --json` | `./b3d capabilities --json` |
| 讀取操作規格 | `.\b3d.exe schema game.crowd.steer --json` | `./b3d schema game.crowd.steer --json` |
| 編譯路燈與塔門兩個世界 | `.\editor\python\python.exe -I -B -X utf8 .\two_worlds.py` | `python3 -I -B -X utf8 ./two_worlds.py` |
| 開啟視窗 | `.\editor\b3d-editor.exe` | `./editor/b3d-editor` |

從[建置說明](M20_JETTY_BUILD.md)取得原生編輯器，再依[啟動器說明](M20_JETTY_CLI.md)和[封裝步驟](M20_JETTY_ARCHIVES.md)產生本機預覽。Windows 使用隨附的 Python，Linux 使用系統 Python，圖形介面另需 Tk 和顯示環境。

## 如何判斷 AI 能否接手

1. [雙世界程式](../../examples/jetty/two_worlds.py)分別匯入路燈與塔門，以兩個工作者產生不同的世界清單。輸出含工作空間、來源修訂和世界清單摘要。這兩個靜態場景沒有自動綁定燈塔任務。
2. [可攜性驗收](../../scripts/check_m20_jetty_portable.py)先檢查受信任的歸檔，再解開到含中文與空格的私人目錄。範例結束後，另一個 CLI 程序只用相對工作空間路徑查詢原資產，核對修訂和引用的世界。驗收結束會清除測試副本，直接執行範例則保留工作空間。
3. [兩實例與雙視圖實測](M20_JETTY_TEST.md)檢查改動一個實例的 NPC 避障策略、拒絕不匹配的版本，以及一個視圖換格時另一個視圖保留歷史。渲染驗收走 CPU，未證明實體 GPU 的時域效果。

## 交付包複驗

[兩平台讀回結果](M20_JETTY_PORTABLE.json)顯示路燈為 12 個節點、12 份網格，塔門為 1 個節點、1 份網格。兩個世界的清單摘要分別與另一平台相同。Windows 2,142 份檔案及 Linux 159 份檔案在測試前後均與對應清單吻合。[Windows 著色器測試](M20_JETTY_SHADER.md)另確認移動資料夾後使用隨包的 Python，缺件時會拒絕編譯。

從專案根目錄執行所在平台的命令。僅在信任產品及驗收程式時執行。Python 需支援 `hashlib.file_digest`，Linux 另需支援 tar 安全解壓過濾。

```powershell
python -I -B scripts/check_m20_jetty_portable.py dist/B3D-Jetty-aa96688/windows-x64 --inventory-sha256 5aabcb4c389a1d6496e03c79009a490bef26ded5dfe3080ad6a434d3e22347c0
```

```bash
python3 -I -B scripts/check_m20_jetty_portable.py dist/B3D-Jetty-aa96688/linux-x64 --inventory-sha256 94d8971adc7f0f77588afdba665f6df141e1486d6404abf848dd5714467b542f
```

## 版本邊界

Jetty 能在實例間選用已連結的評分器。要改寫評分函式並在隔離的研究宿主裡試驗，請使用[獨立研究套件](M19_SCORER_KIT.md)內的 CLI。套件中的 `npc_clearance` 研究模式晚於 Jetty，無法直接透過原包的 `b3d` 啟動。

Jetty 僅更新獨立編輯器的本機開發預覽。它不替換 [Inlet](DELIVERY.md) 的玩家、專服、SDK、編輯器或既有發行索引。Inlet 的可攜目錄工具固定在舊版索引，Jetty 請使用隨包的 `b3d`。不要把兩版的產品混裝到同一個目錄。Jetty 未正式簽署，也未取得獨立主機發行資格。
