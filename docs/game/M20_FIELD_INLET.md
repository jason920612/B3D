# Inlet 離線工具與四產品演練

本輪使用 Windows 11 和同一主機的 Ubuntu WSL2，從一份工具包解開 20 個檔案。兩端各自以全新的工作目錄和一次性挑戰碼執行玩家、編輯器、專服及 SDK。八項都完成了原始資料採集及複核，合計 220 個證據檔。前後 16 份環境清單皆指定共用主機。八項資料在管理端都被 `field_not_independent` 拒絕，未取得獨立或乾淨主機資格。

## 核對材料

| 輸入或結果 | SHA-256 |
|---|---|
| `index.json` | `4d8dd0b131da7ffb86b80f88c31d071e2e8a20abc0b599306d6f98f1079b3d60` |
| `B3D-M20-field-plus-c1879b11.zip` | `c1879b110d6cc4d14d4a67f7983b10c033720288152f14069c0dcbe902678f6b` |
| [Windows 主機清單](M20_MACHINE_INLET/windows-x64.json) | `e275fa0347e3521bf4db30f0eff749f80fb7c1d62b02cb647a9f7f8f239e858b` |
| [Linux 主機清單](M20_MACHINE_INLET/linux-x64.json) | `e7efcea237b23eb6d94cc28fe2fa9fe888846a674e1de8e4d81e0e8973d1685c` |
| [八項複核結果](M20_FIELD_INLET.json) | `eb382b9d8e27f0d6b10a10501635d46134c6b7653a8947721c66df8a77ef9a7f` |

發行識別碼為 `c24046637c2ae33eb7b86cd5ce55851536e23fe595943c786764d65eb330d41e`。依固定索引驗證八包檔名、位元組數與摘要，並使用工具包內腳本直接採集。另從 Windows ZIP 與 Linux tar.gz 玩家原包各讀出 `gate` 和 `lamp`，依世界名稱的 UTF-8 SHA-256 找到 `worlds/<摘要>.json`。四份檔案都和[兩世界並行重建](M20_PARALLEL_WORLDS.md)的對應 `scene.json` 逐位元相同，世界版本與內容摘要也符合索引。

建置時另留存 [Windows NTFS](M20_MACHINE_INLET/preflight/windows-x64.json)、[WSL 建置磁碟](M20_MACHINE_INLET/preflight/linux-build-volume.json)及 [WSL 暫存磁碟](M20_MACHINE_INLET/preflight/linux-x64.json)三份環境清單。索引生成後重新量測兩端建置磁碟，核對系統、CPU、記憶體、GPU、系統庫、工具、檔案系統及總容量，結果皆與建置期間一致。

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
