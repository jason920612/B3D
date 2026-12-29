# Seawall　雙向接手存檔與碼頭回放

[玩家操作](SEAWALL_PLAY.md) · [封裝資料](M20_SEAWALL_BUILD.md) · [隔離驗收](M20_SEAWALL_PROFILE.json) · [雙向回放](M20_SEAWALL_REPLAY.json)

本次從候選 `489a94d4f68161b2955fe2981eb862c316a78bfcdcd47730e653d7ea18f128c5` 的兩個玩家壓縮檔分別解壓，各組使用新的私有目錄。執行前後透過發行索引檢查玩家內容。Windows、Linux 共用一台開發機，未驗證乾淨帳戶、獨立 Linux 顯示卡或實體異機連線。

## 從駕駛座接手

兩端各自在雨天碼頭跑完全程，再開另一程序於第 2,800 步在車上存檔。各自另用新目錄讀回自己的存檔，再只帶入另一平台的存檔重開一局。Linux 另以[最小環境](M20_MINIMAL.md)從本平台進度續玩一次。七次均在第 5,602 步完成任務，獎勵各一次。權威終態為 `4366004e7d9cce28f71592e46f8702d16538dda76f0c626aeeae85d6ed72722d`。效果物理摘要為 `72bd6ebd3a69257213fb870726e07dc2c9301e73617048bbddedd50333164b2a`。

與 [Harborlight](M20_HARBORLIGHT_PROFILE.md) 相同，兩份存檔的實例識別碼、髮束第 14 個綁定點與相應曲線綁定點的第一個分量、檔內摘要不同。這兩個座標值只相差浮點末位，不影響本次權威結果。Linux 最小環境掛入 48 份系統庫，47 個受追蹤的執行映射均在其中。另有一份動態載入器。

## 用另一平台的記錄重新模擬

兩端各產生一份完整的 `island.trace.1`。比對全部 5,602 步，位置、動作、事件、任務階段、獎勵、效果與玩法摘要均一致。木柵在第 262 步破裂，第 282 步穿過缺口。六個碼頭階段依序始於第 1、262、394、425、455、516 步。從破裂至浮標升起，角色未遇阻擋或懸空，最大單步位移約 6.67 公分。

| 錄製端 | 回放端 | 實測結果 |
|---|---|---|
| Windows | WSL2 無視窗 | 讀完 5,602 步，權威終態和效果摘要一致 |
| WSL2 | Windows 無視窗 | 讀完 5,602 步，權威終態和效果摘要一致 |
| WSL2 | Windows D3D12，RTX 4060 | 同一份追蹤以雙鏡頭回放，粉塵預算為零，兩個鏡頭各繪製 1,085 幀，檢查第 270 步的畫面後繼續至第 5,602 步，終態一致 |

此處幀數是回放期間繪出的畫面數，不能據此推論即時幀率。另與[雙平台 QA](M20_QA.md)的燈塔追蹤核對，確認來自同一套玩家執行檔。隔離報告共複驗 15 份玩家程序日誌、三份燈塔圖形擷取及六份碼頭存檔。雙向回放另驗證錄製檔、五份玩家輸出及一張碼頭雙鏡頭擷取。

## 重驗

先依[隔離玩家流程](M20_DOCK_PROFILE.md#重驗)完成同版兩端的存檔和互換，將候選改為 `seawall`。本次使用 Windows 的 `.runtime/m20/seawall-profile-win` 及 `.runtime/m20/seawall-exchange-win` 和 WSL 的 `$HOME/seawall-profile-linux` 及 `$HOME/seawall-exchange-linux`。使用另取的可信發行索引摘要。以下列出本機原始命令，重驗時所有輸出均改為新路徑。

兩端從專案根目錄執行[原包驗收腳本](../../scripts/m20_dock_replay.py)。先在 Windows PowerShell 及 WSL 各錄製一次。

```powershell
$argsCommon = @('.runtime/m20/seawall/packages/index.json', '--index-sha256', 'd702db2bdd1f473465dfa40c87e0f652d4307464e62eaf9384811cba8fca5923')
$tool = 'scripts/m20_dock_replay.py'
python -X utf8 -B $tool @argsCommon --output .runtime/m20/seawall-record-win
```

```bash
tool=scripts/m20_dock_replay.py
common=(.runtime/m20/seawall/packages/index.json --index-sha256 d702db2bdd1f473465dfa40c87e0f652d4307464e62eaf9384811cba8fca5923)
python3 -X utf8 -B "$tool" "${common[@]}" --output "$HOME/seawall-record-linux"
```

確認兩份錄製成功，再各自載入對方的記錄。第三組會啟動遊戲視窗。

```bash
python3 -X utf8 -B "$tool" "${common[@]}" --output "$HOME/seawall-replay-linux" --peer .runtime/m20/seawall-record-win
```

```powershell
$linuxHome = (wsl.exe -d Ubuntu --exec printenv HOME).Trim()
$peer = "\\wsl.localhost\Ubuntu$($linuxHome.Replace('/','\'))\seawall-record-linux"
python -X utf8 -B $tool @argsCommon --output .runtime/m20/seawall-replay-win --peer "$peer"
python -X utf8 -B $tool @argsCommon --output .runtime/m20/seawall-split-win --peer "$peer" --backend d3d12
```

最後在 WSL 指向本輪重新產生的隔離報告並彙整。

```bash
python3 -X utf8 -B "$tool" "${common[@]}" --profile docs/game/M20_SEAWALL_PROFILE.json \
  --summarize .runtime/m20/seawall-record-win "$HOME/seawall-record-linux" \
  .runtime/m20/seawall-replay-win "$HOME/seawall-replay-linux" .runtime/m20/seawall-split-win \
  --output .runtime/m20/seawall-replay-summary.json
```
