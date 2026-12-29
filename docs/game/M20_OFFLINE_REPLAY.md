# 從最終離線 ZIP 回放另一平台的任務

[Harborlight 四次運行結果](M20_HARBORLIGHT_OFFLINE_REPLAY.json)來自 Windows x64 及同機 WSL2 Ubuntu x64。兩端分別從外層 ZIP 解出原封玩家，執行雨天碼頭任務，再從同份 ZIP 另開一個乾淨目錄重播對方的錄製。四次皆於第 5,602 步完成返港、燈塔點亮、獎勵一次。兩份錄製的每步狀態摘要完全一致。原始追蹤檔的 SHA-256 不同，例如初始幾何座標在浮點數末位有差異。這項檢查只涵蓋無視窗模式，同機結果無法證明異機相容性。

## 重跑

以下給發行驗收人員使用。需要 Python 3.12 或已提供 tarfile.data_filter 的 Python 3.10 以上版本。從工作樹根目錄執行，請先確認[離線包摘要](M20_LOCAL.sha256)來自可信來源。工具會啟動原生玩家。每次使用新的輸出目錄。

```powershell
$zip = 'dist/B3D-M20-offline-6206af89.zip'
$pin = '57e6952f572776cb1ed8a018ec0b099b3e29e3655a221537770a93ad02cfb8c4'
$base = '.runtime/m20/replay-check'
$tool = 'scripts/m20_offline_replay.py'
python -B $tool $zip --sha256 $pin --output "$base/windows"
wsl.exe -d Ubuntu -- python3 -B $tool $zip --sha256 $pin --output "$base/linux"
wsl.exe -d Ubuntu -- python3 -B $tool $zip --sha256 $pin --output "$base/to-linux" --replay "$base/windows"
python -B $tool $zip --sha256 $pin --output "$base/to-windows" --replay "$base/linux"
python -B $tool $zip --sha256 $pin --compare $base --output "$base/report.json"
```

前兩次執行各保存一份原始 rainy.jsonl。回放前核對發行版、外層 ZIP 和來源追蹤檔摘要。最後的[比對工具](../../scripts/m20_offline_replay.py)再次核對兩端玩家包與索引，檢查每步連續性、逐步狀態摘要、兩次跨平台回放的最終狀態與單次獎勵。
