# M20 選配差分更新與原生回退

Windows x64 和同機 WSL2 Ubuntu x64 都實測兩條路線。第一條從 Harborlight `6206af89` 升至 Seawall `489a94d4`。第二條從 Seawall 切換至較早的 Foundry `72725643`，由臨時測試倉以新一代中繼資料授權，沒有重播舊中繼資料。每條路線使用起始版的原封安裝器。兩平台共 12 個獨立安裝根和空快取，執行 144 筆命令。[實測摘要](M20_DELTA_INSTALL.json)列出索引、測試來源、原始報告、整包與進度的 SHA-256。

## 安裝前核對

來源版更新器以 `python -B -m b3d.m20_update update` 執行，第一次安裝走原有下載流程。更新時加入 `--delta-base-sha256`，傳入舊版玩家的 `artifact_id`。新包在 TUF 中的長度和 SHA-256 仍須與索引及重新組成的檔案一致。驗收另讀回快取檔案和實際安裝的玩家與安裝器，再按各版清單比對。

| 安裝路線與快取 | Windows 玩家 | Linux 玩家 |
|---|---|---|
| Harborlight → Seawall，舊包完整 | 差分 3,115,397 位元組，省 16.01% | 差分 4,383,556 位元組，省 9.34% |
| Harborlight → Seawall，舊包缺失或等長損壞 | 下載 3,709,074 位元組，1 段 | 下載 4,835,361 位元組，2 段 |
| Seawall → Foundry，舊包完整 | 差分 3,331,054 位元組，省 9.30% | 差分 4,148,576 位元組，省 9.80% |
| Seawall → Foundry，舊包缺失或等長損壞 | 下載 3,672,742 位元組，1 段 | 下載 4,599,231 位元組，2 段 |

完整舊包各發出一次差分請求，沒有請求原包。缺件與等長損壞分別測試，均回報 `source_unavailable`，只下載完整產品。更新器的請求總數、範圍、狀態碼及傳輸位元組數均與伺服器記錄逐一相符。表中傳輸量僅計產品或差分資料，未計信任中繼資料、索引及 HTTP 標頭。這組數據不能推算使用者的整體安裝時間。

12 個案例都先嘗試使用時間戳簽章不符的測試倉，全部收到 `PERMISSION_DENIED`。伺服器記錄的目標資料請求為零，舊安裝狀態檔與第 300 步的進度摘要未變，未發布新包或新版解壓目錄。隨後用同一快取和安裝根從有效測試倉更新。

## 存檔與回退

目標版讀取原進度、另存結局並再次重開。再由起始版安裝器執行 `game.install.rollback` 回到各自起始版本，兩版都通過清單核對。12 次回退皆可從原始存檔返港。兩版均於第 5,207 步完成，終態摘要相同，回退及續玩沒有改動兩份進度。

## 重現

使用[測試依賴](../../scripts/requirements-m20-updater.txt)、三版的 `packages/` 及 Harborlight 與 Seawall 的 `離線 測試/` 目錄。在開發工作樹的根目錄以各自平台的 Python 執行[驗收腳本](../../scripts/check_m20_delta_install.py)，報告使用新檔名。

```powershell
$forward = @(
  '-B', 'scripts/check_m20_delta_install.py',
  '--before', '.runtime/m20/harborlight/packages',
  '--after', '.runtime/m20/seawall/packages',
  '--before-sha256', '36a61ec369079b4786113e540f32a492d065f0f6548586fc347126d1424e1c9d',
  '--after-sha256', 'd702db2bdd1f473465dfa40c87e0f652d4307464e62eaf9384811cba8fca5923'
)
$reverse = @(
  '-B', 'scripts/check_m20_delta_install.py',
  '--before', '.runtime/m20/seawall/packages',
  '--after', '.runtime/m20/foundry/packages',
  '--before-sha256', 'd702db2bdd1f473465dfa40c87e0f652d4307464e62eaf9384811cba8fca5923',
  '--after-sha256', '80d31d39d0e3b73cb498560ed63bce84744a02a796cbb1399689d987cb07ae4b'
)
$out = ".runtime/m20/delta-$([guid]::NewGuid().ToString('N'))"
$linuxHome = (wsl.exe --exec printenv HOME).Trim()
foreach ($route in 'forward', 'reverse') {
  $options = if ($route -eq 'forward') { $forward } else { $reverse }
  & .runtime/m20/tuf-venv/Scripts/python.exe @options --report "$out/windows-$route.json"
  if ($LASTEXITCODE) { throw 'Windows delta test failed' }
  wsl.exe --exec "$linuxHome/.cache/b3d/updater-beacon/bin/python" @options --report "$out/linux-$route.json"
  if ($LASTEXITCODE) { throw 'Linux delta test failed' }
}
```

本輪使用[臨時簽章測試倉](../../scripts/m20_delta_fixture.py)與回送 HTTP。結果僅代表來源版更新器及本輪受測的玩家包。未重新封裝可攜更新器，未接觸正式簽署服務或切換發行通道。
