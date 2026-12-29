# M20-A08｜Inlet 原包存檔驗收

Windows 與 Linux 的三個世界都通過 CLI、F5、F9 驗收。兩平台的存檔綁定、衝突與續玩結果一致，六份玩家封裝和解開的檔案都保持原樣。

本項只驗證玩家在不同修訂間保留進度的行為。[隔離增量開發版](M20_REVISION_SLOTS.md) 與[本次原包結果](M20_INLET_SLOTS.json) 分開記錄。本次直接在暫存目錄展開 Causeway、Estuary、Inlet 的 Windows 與 Linux 玩家原包。腳本核對固定索引、封裝、清單、各檔摘要後才執行，結束後再驗一次，不重連結、不替換程式或清單。

## 判定原則

`island.save.2` 以模擬世界、內容摘要及封裝場景的來源、ID、修訂共同辨識存檔。發行名稱與檔名不參與判定。Estuary 的 `gate`、`lamp` 與 Inlet 同修訂。內建的 `coast` 另依原生玩家與專服建置內容決定修訂，兩版間會改變。

- 玩家以新版 `--world` 開新遊戲時，同修訂可重用檔名。異世界或異修訂的目標檔返回 exit 2 與 `REVISION_CONFLICT`，提示改用新檔名且原檔位元不變。預設入口也套用相同規則。
- `--load` 以檔案內的舊修訂繼續。檢查從 tick 1400 玩到 5207 並回寫同一個舊檔副本。另驗證 Causeway 進度可另存新檔，無法寫入既有 Inlet 進度。
- F9 在新槽不存在時只回退到同修訂舊槽。F5 依修訂分槽保留舊檔，F9 可再次讀取。正例使用 Estuary 的 gate、lamp，以及 Inlet 的 coast。反例均來自 Causeway。
- 兩平台都指定軟體繪製並驗證實際後端。Windows 只向本次隱藏視窗傳送按鍵訊息。Linux 使用獨立 X11 虛擬顯示與 xdotool，核對玩家 PID、讀取後的實例標題與儲存進度。此項不涵蓋實體鍵盤、獨立機器或安裝器切換。

## 重跑

使用 Python 3.11 以上，三個輸入各為含 `index.json` 與原封玩家壓縮檔的目錄。依既有驗證管道取得可信 Inlet 索引摘要。Windows 直接執行下列命令，Linux 在已配置的獨立 X11 虛擬顯示下加上 `--isolated-x11`。只測命令列可加 `--cli-only`，此時輸出 `events` 為空值，不能宣稱驗過快捷鍵。

    python -B scripts/check_m20_inlet_slots.py <causeway-packages> <estuary-packages> <inlet-packages> --inlet-sha256 <sha256>
