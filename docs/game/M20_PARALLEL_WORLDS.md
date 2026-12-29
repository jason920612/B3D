# M20 兩世界並行重建驗收

Windows 11 與同機的 Ubuntu WSL2 同時重建 Causeway 的大門 `gate` 和路燈 `lamp`。每個世界各有四次獨立 CLI 編譯，四份結果的檔名與內容逐位元相同。每個世界的四個本機匯入版本都不同，轉成可攜來源後只對應一個識別。兩個世界各自有不同的可攜來源、世界版本及內容摘要。

[本輪機器可讀紀錄](M20_PARALLEL_WORLDS.json) 的 SHA-256 為 `96d6fa843f3a473d8a5c54079e9f778241d014f2bf29124494d4b44771314268`。重跑會有不同的時間紀錄。跨次核對請比對 `worlds`、`inputs` 和 `reference_sha256`。

| 世界 | 每份檔案 | 每份位元組 | 世界版本 `world_revision` |
|---|---:|---:|---|
| `gate` | 16 | 28,226 | `61516b3f34221aefd3f9530c64f2f66243ab189fcc077ec05ccba800f41c1337` |
| `lamp` | 15 | 23,731 | `e71e4cc85083b0f6256263c0f028ffac6b43adc053ffcf68186670704baa69ad` |

## 如何判定

1. [檢查程式](../../scripts/check_m20_parallel_worlds.py) 在兩端各建立六個含空格及中文的獨立暫存目錄，分別指定 `TEMP`、`TMP`、`TMPDIR`。每端四個工作區用 `python -B -m b3d execute --stdin --json` 匯入配方產生的 glTF，使用各自的本機 revision，透過 `game.asset.compile` 的 `release=true`、`portable=true` 和 `package_path` 產生可攜資產。
2. 每端另啟兩個 [Causeway 生成器](../../scripts/m20_causeway_worlds.py) 程序，分別在獨立工作區重建整組世界。每次都核對兩個世界的可攜來源版本、清單摘要和內容摘要。以共用的同步目錄協調兩端，在 CLI 匯入完成後同時啟動編譯與生成器。
3. 每份 CLI 輸出都檢查完整的資料塊、世界清單及世界指標，再由 M20 的 `world_data` 重組含世界識別的 `scene.json`。表中數量包含此檔案。按相對路徑逐檔比對實際位元組，總計讀回 124 個檔案。`file_map_sha256` 是相對路徑至各檔案 SHA-256 對照表的摘要。
4. 另外比對[凍結的 Causeway M8 紀錄](M20_CAUSEWAY_M8.json)。配方、兩份原始 glTF 和移除 `_b3d_world` 後的場景摘要皆一致。改採 `b3d.portable/1` 後，清單識別與舊版不同。原有發行索引和封裝均未重寫。
5. 在結果的暫存副本分別插入一個換行位元組、清空一份生成器世界紀錄、重用另一個程序的暫存路徑摘要。三次複核都拒絕產生成功報告。

| 執行環境 | Python | 同時執行程序 | 程序存活區間交集 |
|---|---|---:|---:|
| Windows | 3.11.9 | 6 | 885.6 ms |
| WSL2 Ubuntu | 3.14.4 | 6 | 833.4 ms |
| 兩端合計 |  | 12 | 813.8 ms |

以上時間取各程序建立後到完成讀回之間的交集，包含排程與 I/O 等待。這項量測只用來確認工作有重疊。兩端均使用 M8 現有的 `windows-x64` 目標格式。WSL2 是另一個編譯環境，本輪未驗證獨立實機、發行授權或原生播放器。

## 重現

在 Windows 專案根目錄執行，WSL Ubuntu 須能在相同目錄讀取原始碼。兩端需 Python 3.11 以上。請選短的本機路徑，保留同步目錄及結果直到比較結束。

```powershell
$run = ".runtime/m20/pw-$([guid]::NewGuid().ToString('N').Substring(0, 10))"
New-Item -ItemType Directory "$run/sync" | Out-Null
$job = Start-Job -ArgumentList $PWD.Path,$run -ScriptBlock {
    param($repo,$run)
    Set-Location -LiteralPath $repo
    python -B scripts/check_m20_parallel_worlds.py run "$run/win" --work-root $run --sync "$run/sync"
    if ($LASTEXITCODE) { throw 'Windows build failed' }
}
wsl -d Ubuntu --exec python3 -B scripts/check_m20_parallel_worlds.py run "$run/linux" --work-root /tmp --sync "$run/sync"
$linuxExit = $LASTEXITCODE
Receive-Job -Job $job -Wait -AutoRemoveJob -ErrorAction Stop
if ($linuxExit) { throw 'Linux build failed' }
python -B scripts/check_m20_parallel_worlds.py compare "$run/win" "$run/linux" "$run/summary.json"
```

每個 `run` 及 `compare` 目的地都必須是新路徑。若兩端分時執行，可兩邊同時省略 `--sync`，此時只要求各端六個程序確有重疊，不保證跨端同步。
