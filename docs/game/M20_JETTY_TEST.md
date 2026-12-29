# Jetty　原封編輯器的雙實例與換格驗收

本項對照 [Jetty 編譯設定](M20_JETTY_BUILD.md)。Windows 採用 [1d2f1b2](https://github.com/jason920612/B3D/commit/1d2f1b26214159e152ec9ca6b48e1175eb7cff01)，Linux 採用 [7d9f157](https://github.com/jason920612/B3D/commit/7d9f1571be5a994f01aa9f7ded612982955ecdb8)。兩者的 `game/`、`b3d/` 差異為 Windows 著色器使用的直譯器路徑設定。

在原封的 `editor/` 以獨立程序啟動該產品的 `python -m b3d`，再直接執行同一份原生宿主。Windows 用內附 Python，Linux 用系統 Python。這裡不依賴 Blender 或模型服務。[目錄外啟動器](M20_JETTY_CLI.md)另行驗證。

## 本機實測

| 原始紀錄 | 產品檔案數 | 創作 CLI 呼叫 | 雙視圖影格（創作 CLI／原生比對） | 最大深度差（公尺） | 最大線性 RGB 通道差 |
|---|---:|---:|---:|---:|---:|
| [Windows x64](M20_JETTY_TEST_WINDOWS.json) | 2,139 | 12 | 6／48 | 2.03 × 10⁻¹³ | 6.77 × 10⁻⁹ |
| [WSL2 Ubuntu x64](M20_JETTY_TEST_LINUX.json) | 156 | 12 | 6／48 | 2.03 × 10⁻¹³ | 6.77 × 10⁻⁹ |

表中誤差為同一平台的原生換格影像與獨立切鏡對照差值。[跨平台比對](M20_JETTY_TEST_PAIR.json)另讀取兩個工作空間的 6 組創作 CLI 影像。每組的可見實體與深度均相同，RGB 通道最大差為 5.56 × 10⁻¹⁷ 以內，影像摘要不同。海岸的重用像素數依序為 0、116、0，城市為 0、116、45。

兩端的三份參數規格與轉向結果一致。西側行人第 2、3 步的水平速度約為 (3.602, −1.740) m/s，東側保持 (4, 0) m/s。第 4 步兩側皆恢復直行。平台與庫鎖仍不得互換。初次 Windows 建置也曾在開發機通過上述功能，但著色器直譯器路徑仍指向原建置環境。修正後重新編譯並重跑，本頁只採用最終版結果。

## 驗收內容

- 從產品查詢 `game.crowd.steer`、`game.npc.step` 與 `game.render.stream`，確認策略摘要與每視圖的 `rebase` 欄位可探索。實際呼叫轉向和串流，`game.npc.step` 在這裡只查詢參數。
- [避障策略](M14_SWAP.md)以單次 CLI 請求讓 `west` 和 `east` 同步起跑。第 2 步只切換西側的 `clearance.v1`，核對原生登錄的靜態庫摘要與建置檔相同，東側實例檔不變。嘗試以另一平台的真實策略摘要推進西側，必須回報 `CAPABILITY_UNAVAILABLE`，兩份實例檔逐位元不變。另一程序補跑東側，第 3 步反轉輸入順序，不再指定策略，確認西側仍繞行，東側仍直行。第 4 步切回 `sample.v1` 並核對兩側都恢復初始結果。這個回退只切回評分策略，沒有倒轉模擬時間。
- 在同一工作空間為 `coast` 與 `city` 建立兩個實例，從創作 CLI 提交雙視圖串流。分別讀回 3 幀 32 × 24 影像，檢查畫面深度、RGB 與重用像素。第 3 幀只有海岸換格，城市仍須使用上一幀的歷史。
- [原生驗收](../../scripts/check_m20_jetty_stream.py)另以[既有案例](../../scripts/m12_rebase.py)在原點、負十億與正十億公尺各跑雙視圖八幀。比對每個像素與獨立切鏡對照，核對兩實例各自綁定相同快照，逐幀驗證影像檔的 SHA-256 與檔名相同。另驗固定探針、極近遮擋、錯誤格址隔離及渲染前後的世界狀態與事件。

## 重跑

使用信任的 [Jetty 建置](M20_JETTY_BUILD.md)，以 Python 3.11 以上在專案根目錄執行[驗收程式](../../scripts/check_m20_jetty.py)。以下沿用建置指令的 `root` 變數，內含 `editor/` 和 `build/`。若使用另行解壓的產品，改用對應 `editor/` 的完整路徑，並從同次建置的可信紀錄取用靜態庫摘要。輸出選用私人、尚不存在的短路徑，保留本機工作空間、原始回應和影像。驗收器先後兩次掃描產品，對每個檔案計算 SHA-256 並比對完整檔名集合與內容。這個檢查只證明執行期間原件未變，來源信任須在執行前另行確認。

```powershell
$pin = (Get-FileHash "$root/build/b3d_npc_clearance.lib").Hash.ToLowerInvariant()
python -I -B scripts/check_m20_jetty.py --editor "$root/editor" --library-sha256 $pin --output .runtime/j-proof
if ($LASTEXITCODE) { throw 'Jetty acceptance failed' }
```

```bash
set -e
umask 077
pin=$(sha256sum "$root/build/libb3d_npc_clearance.a" | cut -d' ' -f1)
python3 -I -B scripts/check_m20_jetty.py --editor "$root/editor" --library-sha256 "$pin" --output "$HOME/j-proof"
```

若兩份原始輸出均可在 WSL 讀取，從倉庫根目錄執行[逐像素比對](../../scripts/check_m20_jetty_pair.py)。

```bash
python3 -I -B scripts/check_m20_jetty_pair.py --windows .runtime/j-proof --linux "$HOME/j-proof" --output "$HOME/j-pair.json"
```

僅公開各平台的 `report.json` 和比對結果。隨機實例 ID、各次快照及平台相關的執行檔會影響部分摘要。此項採用 CPU 光線查詢與時域重建，未驗證 GPU、獨立實體主機或穩定版資格。
