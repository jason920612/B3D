# M3 · Pulse 動力雕塑

Pulse 是一件可編輯的桌上玩具。作品利用 CLI 建立琺瑯底座、四面鼓、弧形導軌、旋鈕、格柵與燈光，登錄並執行一個自訂拱門生成器，再將四顆球的彈跳運動寫進同一場景。所有模型由本機程序生成，無需下載素材。

## 建置完整示範

在 PowerShell 進入專案根目錄，依 [初次設定](QUICKSTART.md) 確認本機 Python 與 Blender，執行以下命令。

```powershell
python scripts/showcase.py
```

第一次使用 `demo/m3/showcase`，已有成果時在該目錄建立全新的 `run-*` 子目錄。終端首行會顯示確切路徑。可改用 `python scripts/showcase.py --draft` 快速檢查構圖。草稿只使用簡化拱門並拍攝靜態預覽，不執行工具和動畫驗證。

| 產物 | 用法 |
|---|---|
| `showcase.blend` | 開啟後按空白鍵播放 1 至 96 幀。調整攝影機或燈光後按 F12 重新渲染 |
| `preview.png` | 第 1 幀的 1600 × 1000 靜態海報 |
| `motion.mp4` | 無聲 H.264 動畫，24 fps，4 秒。OptiX 版本為 1280 × 800，CPU 備援為 960 × 600 |
| `report.json` | CLI 操作順序、輸入摘要、工具鎖、程序化網格摘要、求解器設定及輸出位置 |
| `workspace` | 可繼續使用的 B3D 工作空間。場景名稱為 `pulse` |

## 接手工作空間

以下操作只讀取已提交資料。若使用重建副本，請將路徑改成該次終端首行顯示的目錄。

```powershell
$ws = '.\demo\m3\showcase\workspace'
.\b3d.cmd scene inspect pulse --workspace $ws --json
.\b3d.cmd tool inspect pulse.canopy@1.0.0 --workspace $ws --json
.\b3d.cmd schema sim bake --json
```

[示範主程式](../scripts/showcase.py) 每次以獨立 CLI 程序送入一個 1.0 JSON 請求。先執行 workspace.init 與 scene.create，再執行 tool.register、tool.install、tool.run。工具回傳的網格由 scene.run 提交。sim.run 使用兩個工作程序的配置求值，sim.bake 更新同名物件的位置，scene.inspect 從新程序讀回場景並確認物件存在。

[拱門工具](../examples/showcase/canopy/manifest.json) 決定薄荷青圓管的曲率與截面。[造型及動態參數](../scripts/showcase_design.py) 的 STATIONS 定義四組位置、鼓面高度、週期、相位及顏色。不同鼓面有自己的接觸高度，理想彈性恢復係數為 1，重力大小取 4.36 m/s² 以控制視覺節奏。各週期整除 96 幀，適合循環播放。運動使用獨立的球面對水平鼓面模型，不模擬其他裝飾物的碰撞。

工作空間保留 CLI 提交的建模及動畫版本。最後由 [獨立 Blender 輸出程序](../scripts/showcase_render.py) 讀取該版本，在副本上設定 Cycles、色彩、降噪和相機檢視，另存作品檔並渲染。直接修改作品檔不會同步回工作空間。

