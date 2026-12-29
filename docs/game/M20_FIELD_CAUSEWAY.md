# Causeway 四產品與編輯器補充演練

本輪使用同一台 Windows 11 開發機及其 Ubuntu 26.04 WSL2 環境。八次演練均指定共用硬體，前後共 16 份主機清單。每輪通過收集與完整性核對，外機資格均由管理端以 `field_not_independent` 拒絕。沒有取得乾淨機、獨立機或正式散布資格。

## 輸入與輸出

| 資料 | SHA-256 |
|---|---|
| 原封八包的 `index.json` | `551a545ae567ecd5b21db672d2e95d3fa7d2b63ab61e8215816ae3d4b93bb727` |
| `B3D-M20-field-plus-1c463ea0.zip` | `1c463ea0457113a3403bbd8091e7aaddeef6de0d966ecff38e7b126adb6ef346` |
| [Windows 機器清單](M20_MACHINE_CAUSEWAY/windows-x64.json) | `6f5e184a51b9098e0b7a99b4a31b0b52e2ea226dd2e937d8e9a0c070756be083` |
| [Linux 機器清單](M20_MACHINE_CAUSEWAY/linux-x64.json) | `e4012820bb28b6544c76b36b633b6f1c9892e044b2361731bff39b3582bef642` |
| [八項複核摘要](M20_FIELD_CAUSEWAY.json) | `ccf5477bb265d2493e9b85d6daf05edbf4f54d6bec97424d652ccb9448ac74f9` |

發行識別碼為 `b9b07bbf5993c8562b40c2c5a974555465e613c74bce363b15516a448e8e4df1`。開始前逐包核對平台、產品、大小與 SHA-256，並核對離線工具 ZIP 的 20 個解壓檔。Windows 機器清單採 MSVC x64 開發環境，另固定 Ninja 摘要。Windows 探測值為 `unknown`，Linux 為 `wsl`。

## 複核範圍

| 產品 | Windows x64 | Ubuntu x64，WSL2 |
|---|---|---|
| 玩家 | RTX 4060 的 D3D12 與 Vulkan 完成路線、存檔與讀回 | llvmpipe 的 Vulkan 完成同輪資料收集，硬體核對回傳 `field_vulkan` |
| 編輯器 | 私有 Windows 桌面，D3D12 和 Vulkan 的路燈對照均使用硬體 | 私有 Xvfb 顯示器，Vulkan 使用 llvmpipe 軟體渲染 |
| 專服 | 比對兩個世界、握手、權威世代、步進和關閉 | 同項通過 |
| SDK | 核對九項命令、兩個模組、錯版拒絕與回復 | 同項通過 |

兩端編輯器都使用 [補充驗收](M20_FIELD_EDITOR.md)。每端從選取前到縮放和平移後，共保留四幀 Tk 畫布，每幀從原封 glTF 重算 364 個三角形。編輯器內附專服與原封專服相符。玩家和觀戰者均在步進前建立訂閱，逐步比對三次推送及終態。每端測的是編輯器與當地內附專服間的回環連線。另行委派的 [雙端配對](M20_FIELD_NETWORK.md) 不在本報告內。

共複核 220 份原始證據檔。兩份編輯器 `editor_extra.evidence_sha256` 均由其五份補充檔案重算。共同硬體的兩個編輯器資格欄位保持 false。WSL2 玩家未取得硬體證明，保留空的 `proof_sha256`。原始證據包含本機路徑與連線資訊，僅在內部保留。

## 重現

按 [工具指南](M20_FIELD_GUIDE.md) 執行。兩端編輯器均加 `--editor-extra`，每輪使用獨立挑戰碼、全新輸出目錄及共用主機標記。管理端在專案根目錄執行以下命令。`$index` 為相同八包旁的索引，`$kit` 和 `$extracted` 指原始工具 ZIP 與該次解壓目錄，兩項摘要採上表值。`@folders` 傳入八個各含 `run.json` 的目錄，`$newReport` 必須尚未存在。

```powershell
python -B scripts/m20_field_compat.py --index $index --index-sha256 $indexPin `
    --kit $kit --kit-root $extracted --kit-sha256 $kitPin --output $newReport @folders
```

複核命令保留舊 [Headland 工具組](M20_FIELD_HEADLAND.md) 的 15 檔格式。以本輪程式重驗舊八項資料，摘要仍與舊報告完全一致。
