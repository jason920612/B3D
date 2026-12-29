# Headland 共用主機的四產品離線驗收

本輪在一台 Windows 11 開發機和其 Ubuntu 26.04 WSL2 環境中執行。兩端皆標示 `shared_host=true`。Windows 的系統偵測回傳 `environment=unknown`，Linux 回傳 `wsl`。兩者均未取得獨立主機或乾淨環境資格。這輪不核准對外散發。

## 固定輸入

| 項目 | SHA-256 |
|---|---|
| `index.json` | `8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975` |
| `B3D-M20-field-tools-9a535727.zip` | `8fe24654ded4017c3aa73368296586d5819d395bfb8ea2de103f51b051c7153b` |
| [Windows 量測](M20_MACHINE_HEADLAND/windows-x64.json) | `534c62fee88ffde9f1af39cddedbfe9c90fb648a24e748392e33127d72c024fd` |
| [Linux 量測](M20_MACHINE_HEADLAND/linux-x64.json) | `2889f850187c11c1156f71cf5f33edee6720f16448b97b6e6bee06bf3d85b269` |
| [八項採集結果](M20_FIELD_HEADLAND.json) | `14199ebeb6ca87411d93e580da3e3095e4c24c13e39cd184e1fbf1c03cea9fb3` |

發行識別碼為 `9a53572771c1e8e9768a794152fed574702f5ee969bc853613c409c80dc4c660`。採集前按索引核對八個壓縮包的產品、平台、檔名、大小與摘要。主機清單採用 [離線量測腳本](M20_MACHINE.md)，儲存空間以 Windows NTFS 和 WSL2 ext4 的報告目錄為準。Windows 在 MSVC 開發命令環境內量測，另釘選 Ninja。兩端列出同一型號顯示卡，不足以證明應用程式實際採用該卡。

## 實際結果

每項都從上述工具 ZIP 的解壓副本執行，採用新的挑戰碼和輸出目錄。每輪的前後主機清單都通過資料格式、摘要、時間與環境一致性檢查。八輪都因共用機被 `check_machine` 以 `field_not_independent` 拒絕。沒有使用模擬簽章或正式外機名冊。

| 產品 | Windows x64 | Linux x64，WSL2 |
|---|---|---|
| 玩家 | D3D12、Vulkan 硬體畫面、重播與重開均通過內容核對 | Vulkan 軟體畫面、重播與重開已採集。硬體要求回傳 `field_vulkan` |
| 專服 | 同機兩世界、握手、步進與關閉紀錄通過 | 同項通過 |
| SDK | 九項命令、模組載入與失敗回復通過 | 同項通過 |
| 編輯器 | 路燈修改與讀回，D3D12、Vulkan 各四張硬體畫面通過對照 | 修改與讀回，Vulkan 四張軟體畫面通過對照 |

這八項共核對 210 個原始證據檔。WSL2 兩個圖形產品實際使用 llvmpipe。玩家的硬體檢查未通過，摘要保留 `observation_rejection=field_vulkan` 和空的 `proof_sha256`。編輯器的畫面檢查可獨立比較像素差異，後端記為 `backend_hardware.vulkan=false`。本輪編輯器的 12 張畫面都在第一步擷取，實際步數列於 `editor_ticks`。兩端編輯器的內附專服已比對原包，這輪未執行編輯器多人串流。

Windows 編輯器首次試跑在暫存清理階段遇到 `WinError 5`，未產出 `run.json`。保留失敗目錄，改用新的挑戰碼和目錄重跑完成，僅收錄後一次完整結果。

## 在內部重查

使用 [工具包指南](M20_FIELD_GUIDE.md) 逐一採集。管理端保留原封八包和同目錄的索引，特別是編輯器內附專服需要比對同平台專服原包。以 Python 3.11 以上從專案根目錄執行。傳入八個含有 `run.json` 的獨立目錄，順序不限，輸出檔不得已存在。

```powershell
python -B scripts/m20_field_compat.py --index $index --index-sha256 $indexPin `
    --kit $kit --kit-root $extracted --kit-sha256 $kitPin --output $newReport @folders
```

此命令重新計算每輪原始清單、主機前後測、產品及挑戰碼相關證據。`$extracted` 指向實際使用的解壓目錄。命令按 ZIP 比對該目錄的 15 個檔案。打包後工作樹的 `m19_authoring.py` 已新增模組輸入規則，因此重新打包目前工作樹不能代替上表的原始工具 ZIP。比對檔案本身無法證明主機身分。錯誤索引摘要、錯誤原始清單摘要及重複挑戰碼均經反例確認會被拒絕。若 SDK 或編輯器回傳含路徑的原始檔案或編譯產物，只在受管環境留存。公開摘要不附原始資料，無法單靠這份 JSON 重驗畫面。

真正的外機驗收另依 [獨立實機流程](M20_INDEPENDENT.md) 登記、派發及審核。這個共用主機複核工具不會發出委派、建立簽章或寫入資格資料庫。
