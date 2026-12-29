# M20-A03 與 A04 外機作業包

四產品作業包另含玩家與專服腳本，操作方式見包內 `README.md`。建立時使用 `python -B scripts/m20_host_tools.py pack NEW.zip --all-products`，省略 `--all-products` 則只打包 SDK 和編輯器。已存在的檔案不會覆寫。

若在共用硬體執行 SDK 或編輯器演練，請在 `run` 指令加上 `--shared-host`，使開始與結束時的清單都記錄此狀態。WSL 一律記為共用。未指定該參數也不代表實機身分已核實。

本包只含離線查驗腳本。另帶經核可的 `index.json` 與受測產品的原始壓縮檔，放在同一目錄。每次只執行一項產品。先從受信任的管理者取得作業包和索引的 SHA-256、當次 64 位小寫十六進位挑戰值及主機別名。別名以小寫英文開頭，僅限小寫英文、數字與連字號，最多 32 字元。請使用非特權帳戶、短路徑與專屬的新輸出目錄。

收集器使用 Python 3.11 以上的標準函式庫。Windows 使用 64 位元 Windows PowerShell 5.1，Linux 使用 Ubuntu x64、Bash、awk 和 coreutils。離線驗收機還需下列產品環境。

- SDK 在 Windows 使用已載入 MSVC 2022 x64 和 Windows SDK 的開發者終端，Linux 使用 Clang 21 與支援 C++23 的標準程式庫、libcrypto.so.3、/proc 及 memfd。兩者均需 CMake 3.25 以上和 Ninja。Windows 若無 Ninja 版本資源，可用 `--ninja-sha256` 提供受信任的工具摘要以查詢版本。
- 編輯器需要桌面與 Vulkan 1.3 以上，Windows 另測 D3D12，Linux 另需 Python Tk、SDL2 和 OpenSSL 3。過程會自動開啟視窗。避免輸入及其他操作干擾。

## 從解壓後的作業包執行

以 Windows SDK 及 Linux 編輯器為例。變數由操作者填入當次核可值。反向組合使用同一語法，Windows 選 editor 時不需要 Ninja 參數。

```powershell
python -B scripts/m20_host_tools.py run .\packages\index.json $sha .\sdk-run sdk $challenge $alias --ninja-sha256 $ninjaSha
```

```bash
python3 -B scripts/m20_host_tools.py run ./packages/index.json "$sha" "$HOME/editor-run" editor "$challenge" "$alias"
```

工具先核對索引、產品、清單及各成員，從暫存副本啟動。測前與測後紀錄系統狀態，並比對產品檔案有無改動。Windows 檢查器啟動自己的 PowerShell 程序，使用該版本的預設模組路徑。

- SDK 在含挑戰值的目錄建立外部專案。九次原生回覆涵蓋探查、編譯、載入、執行、拒絕 ABI 2、拒絕錯誤雜湊及復原。驗證原模組仍從 42 推進至 44，核對兩個模組的實際位元組。
- 編輯器經 Tk 操作路燈與另開 CLI 讀回。每個圖形後端各跑四次，對照修改前後與各自熄燈的畫面，核對燈光內容、像素變化、裝置及含挑戰值的原生擷取路徑。查的是第一張繪製的畫面，首幀可能經多次模擬更新，要求畫面與回覆步號一致。

正常結束時帶回整個作業目錄，含 `before.json`、`after.json`、`run.json` 與 `host/evidence/` 下的原始紀錄及 `SHA256SUMS`。回覆、編譯日誌及畫面可能揭露本機路徑、裝置資訊，僅交給授權的驗收者。回傳模組只供核對雜湊。沒有 `run.json` 表示本輪未完成，保留原始錯誤並另開目錄重試。

## 驗收端

由驗收程式先核對獨立取得的索引與作業包摘要、儀器紀錄、時序和回傳檔案清冊，再呼叫 `scripts.m20_host_tools.verify(evidence_dir, index, challenge, mode, platform)`。兩個路徑參數為原始證據目錄和索引檔的 Path，平台為 `windows-x64` 或 `linux-x64`。函式讀取原封套件與證據，不執行回傳二進位檔。成功回傳產品、建置及清單摘要、含挑戰值的證據相對路徑，以及各後端裝置、API 與硬體判定。作業包本身不核准外機資格、不簽章、不變更發布通道。

## 本機試跑範圍

機器來源、挑戰值與管理者簽核的要求見[獨立外機驗收](M20_INDEPENDENT.md)。

預覽版 `6206af89` 使用開發機與同機 WSL2 的原封 SDK 和編輯器測試。兩平台的 SDK 九項回覆核對通過。Windows RTX 4060 的 D3D12 與 Vulkan，以及 WSL2 llvmpipe 的 Vulkan，均完成路燈對照。WSL2 記為共享環境，llvmpipe 記為軟體裝置。這些是開發環境結果，獨立機器和管理者的確認仍待取得。
