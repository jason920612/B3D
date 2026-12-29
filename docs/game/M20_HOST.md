# M20-A01 與 A02 離線主機檢查

用途是把預覽包帶到另一部電腦，不需搬原始碼、Blender、Python 或 SDK。可以分別在桌面和無 GPU 主機執行。工具會建立新目錄，核對指定索引與所選封裝，解壓至含中文和空格的 `離線 測試`，再核對清單與每個成員的 SHA-256。原始封裝和既有專案都不改動。不同次測試請使用不同輸出目錄。

## 攜帶檔案

1. 從已核可的內部來源單獨取得 `index.json` 的 SHA-256，並使用同一來源信任的檢查腳本。隨附的 `SHA256SUMS` 能查出傳輸錯誤，不能單獨證明來源。
2. 保留一份原封未改的 `index.json`。旁邊放同一版、本機平台的 `player` 和 `server` 壓縮檔。只測一種產品時，僅帶該包即可。
3. Windows 帶 [m20_host.ps1](../../scripts/m20_host.ps1)，使用 64 位 Windows PowerShell 5.1 或 PowerShell 7。Linux 帶 [m20_host.sh](../../scripts/m20_host.sh) 和同目錄下的 [m20_host_json.awk](../../scripts/m20_host_json.awk)，兩者保留 LF 換行。使用 Ubuntu x64 的 Bash、awk、GNU coreutils、grep、tar、gzip 和 /proc。awk 讀取器只針對本工具所需的 B3D 單行緊湊 JSON，僅取用固定的 ASCII 欄位。
4. 使用一般帳戶和私有本機檔案系統。Linux 玩家需要 SDL2、OpenSSL 3，圖形模式還需要 Vulkan 及對應驅動。WSL 測試輸出選 Linux 家目錄，避開 /mnt 共享磁碟。

## 執行

範例使用本機預覽版 `17b4d51a`。使用別版應同時更換索引摘要和來源資料夾。使用離線 ZIP 時先完整解開外層壓縮檔，從包含 `scripts`、`docs` 和 `dist` 的目錄執行。保留內層產品壓縮檔供腳本核對。無視窗模式省略最後的圖形選項。

```powershell
$sha = '66476a6d812d07330b468ee139bcda7fc42a7f78bd45df931c1598a9580836ec'
$packages = '.\dist\B3D-M20-preview-17b4d51a'
.\scripts\m20_host.ps1 -Packages $packages -TrustedIndexSha256 $sha -OutputDirectory .\desktop-run -Mode both -Graphics
.\scripts\m20_host.ps1 -Packages $packages -TrustedIndexSha256 $sha -OutputDirectory .\service-run -Mode server
```

```bash
sha=66476a6d812d07330b468ee139bcda7fc42a7f78bd45df931c1598a9580836ec
packages=dist/B3D-M20-preview-17b4d51a
bash scripts/m20_host.sh "$packages" "$sha" "$HOME/desktop-run" both --graphics
bash scripts/m20_host.sh "$packages" "$sha" "$HOME/service-run" server
```

| 模式 | 驗收內容 |
|---|---|
| `player` | 啟動能力查詢，無視窗完成一次任務和七個檢查點。另開程序在第 300 步存檔，確認刻意中止的原因是 `tick_budget`、結束碼為 1。重開後續玩至第 5,207 步，獎勵一次且終態與完整路線相同 |
| `server` | 只解壓專服。以同一支專服執行檔呼叫管理和加入操作。檢查交握、執行期模組清單、錯版加入被拒、正確玩家加入及雙世界隔離。島嶼推進 12 步，控制世界維持 0 步，最後停止這兩個世界 |
| `both` | 執行兩組檢查，加入與錯版請求改由玩家包的 `b3d-client` 發送 |
| `-Graphics` 或 `--graphics` | 搭配 `player` 或 `both`。Windows 分別以 D3D12 和 Vulkan，Linux 以 Vulkan 回放完整輸入。核對指定後端、沒有降級、擷取畫面雜湊和重新讀檔的終態。會開啟遊戲視窗，期間請勿送入鍵盤或滑鼠操作 |

## 帶回證據

只需帶回新目錄中的 `evidence`。不要打包同層的 `authority`，它是本機專服工作目錄。報告、命令和圖形回覆可能包含本機路徑與裝置資訊，交付前先確認接收者權限。

- 腳本結束碼為 0 且 `report.json` 的 `passed` 為真才表示所選流程通過。失敗時以 `stage`、`commands.txt`、各次 JSON 回覆和 `.stderr` 查明原因。無報告或缺少證據均視為未完成。
- 在證據目錄內用 Linux `sha256sum -c SHA256SUMS` 核對傳輸。Windows 可用下列程式。另核對 `index.json` 的摘要與獨立取得的可信值。不同主機應對照同一 `release_id`、`mission_digest` 與 `server_ticks`，並確認 `mode`、`graphics` 符合預定範圍。未執行的項目留空。
- 玩家證據含原始輸入軌跡、存檔及各次啟動結果。圖形模式另有 BMP 與完整裝置資訊。檢視 `renderer.device.software_adapter`，軟體渲染的通過紀錄不能當作實機顯卡驗收。
- 專服證據含原始請求、回覆與啟動後的模組抽樣。只連本機回環，不變更防火牆。跨系統配對另見[連線驗收](M20_HEADLESS.md)。完整程序追蹤另見[執行期依賴](M20_TRACE.md)。

```powershell
Get-Content -LiteralPath .\SHA256SUMS | ForEach-Object {
    if ($_ -cnotmatch '^([a-f0-9]{64})  ([A-Za-z0-9_.-]+)$') { throw 'Unexpected checksum line' }
    $file = $Matches[2]
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $Matches[1]) { throw $file }
}
```

工具沒有驗證主機映像、帳戶是否全新、硬體是否缺少 GPU、其他開發套件有無安裝或外部環境是否斷網。因此 `clean_host_verified` 固定為假。應另存測試機準備紀錄、系統版本、硬體與操作者簽核。本地流程通過不授予[穩定發行](M20.md)資格。

## 本機實測

以 `17b4d51a` 的原始發行壓縮檔測試 Windows PowerShell 與同機 Ubuntu WSL2。將新工作目錄下的 `evidence` 各自帶回 `.runtime/m20/beacon/`，逐一核對檔案數和 `SHA256SUMS`。下表列出帶回的資料夾，檔案數不含校驗表。

| 目錄 | 產品與結果 | 證據檔數 |
|---|---|---:|
| `host-win` | 玩家、專服與獨立客戶端通過。RTX 4060 的 D3D12 回放 3,665 幀，Vulkan 回放 3,670 幀 | 53 |
| `host-linux` | 同一組產品通過，Vulkan 使用 llvmpipe 軟體渲染，回放 3,136 幀 | 45 |
| `host-server-win` | 僅解壓 Windows 專服，兩個世界的步數分別為 12 和 0 | 25 |
| `host-server-linux` | 僅解壓 Linux 專服，兩個世界的步數分別為 12 和 0 | 25 |

兩端從第 300 步的存檔續玩，或以完整圖形回放再重開，皆在第 5,207 步完成，終態為 `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5`。三條圖形路線的幀數只描述實際回放，不能用來推算效能門檻。四次專服測試都拒絕了不相容的模擬摘要，接受正確版本，且模組抽樣未出現受檢的顯示或音訊程式庫。

另在 `host-negative` 建立獨立測試副本。兩平台傳入全零可信摘要時停在 `index`，改用正確索引搭配空白玩家包時停在 `verify-player`。四次均結束碼 1，未啟動產品。各份報告在 `test-{win,linux}-{index,archive}/evidence/report.json`。
