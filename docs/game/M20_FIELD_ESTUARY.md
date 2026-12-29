# Estuary 離線工具與四產品演練

本輪使用 Windows 11 和同一主機的 Ubuntu WSL2，從一份工具包解開 20 個檔案。兩端各自以全新的工作目錄和一次性挑戰碼執行玩家、編輯器、專服及 SDK。八項都完成了原始資料採集及複核，合計 220 個證據檔。前後 16 份環境清單皆指定共用主機。八項資料在管理端都被 `field_not_independent` 拒絕，未取得獨立或乾淨主機資格。

## 核對材料

| 輸入或結果 | SHA-256 |
|---|---|
| `index.json` | `f304167a83b0fd6f7eba3f184fa3959ef401ca0a52ab5a7f69c5ab81342b5674` |
| `B3D-M20-field-plus-1c463ea0.zip` | `1c463ea0457113a3403bbd8091e7aaddeef6de0d966ecff38e7b126adb6ef346` |
| [Windows 主機清單](M20_MACHINE_ESTUARY/windows-x64.json) | `4c0d0971d4716a10b09bf37204261f2c27b19b968985e63d82412e607bd0a438` |
| [Linux 主機清單](M20_MACHINE_ESTUARY/linux-x64.json) | `ded16a5c366928a2db4623aff874351645f3bc7f64e667f04374bcebcfc647dd` |
| [八項複核結果](M20_FIELD_ESTUARY.json) | `b207d203dd9029bb4e8b5993464d01724245571632b33257f34cd713d31b290e` |

發行識別碼為 `870b9c658df7ab636f1197eabf47f5701270bc79638a3dadf56866ff0ecc4a75`。先依固定索引驗證八包檔名、位元組數與摘要，再使用工具包內腳本直接採集。另從 Windows ZIP 與 Linux tar.gz 玩家原包各讀出 `gate` 和 `lamp`，依世界名稱的 UTF-8 SHA-256 找到 `worlds/<摘要>.json`。四份檔案都和[兩世界並行重建](M20_PARALLEL_WORLDS.md)的對應 `scene.json` 逐位元相同，世界版本與內容摘要也符合索引。

## 觀察結果

| 產品 | Windows x64 | Linux x64 |
|---|---|---|
| 玩家 | RTX 4060 D3D12 與 Vulkan 核對畫面、路線、存檔及重開 | 同樣操作，llvmpipe 軟體 Vulkan 未通過硬體檢查 |
| 編輯器 | 獨立 Windows 桌面，D3D12 與 Vulkan 路燈修改前後對照 | 專用 Xvfb 顯示器，llvmpipe Vulkan 路燈修改前後對照 |
| 專服 | 同機兩世界、握手、權威世代、步進及關閉 | 同項通過 |
| SDK | 九次原生命令、兩個模組、錯版拒絕與回復 | 同項通過 |

Linux 玩家的 `observation_rejection` 為 `field_vulkan`，其 `proof_sha256` 保留空值。每台編輯器從選取前到縮放及平移後，共重算四幀，每幀 364 個三角形。兩端均核對內附專服和同平台專服原包，再驗證玩家與觀戰者在步進前均已訂閱、三次逐步推送與終態。這是編輯器使用本機專服的測試，另行採集的[雙端配對](M20_FIELD_NETWORK.md)不在此報告內。

## 重現

依[四產品指南](M20_FIELD_GUIDE.md)和[編輯器補充指南](M20_FIELD_EDITOR.md)執行。所有工作都帶共用機標記，兩次編輯器工作另加 `--editor-extra`。在管理端以原封八包旁的索引、原始工具 ZIP、該次解壓目錄及上表摘要執行下列命令。將 `@folders` 設成八個各含一份 `run.json` 的獨立目錄，`$newReport` 使用新檔名。

```powershell
python -B scripts/m20_field_compat.py --index $index --index-sha256 $indexPin `
    --kit $kit --kit-root $extracted --kit-sha256 $kitPin --output $newReport @folders
```

原始證據含路徑、機器及連線資料，僅保留於管理端。摘要未代替[正式實機驗收](M20_INDEPENDENT.md)或授權。
