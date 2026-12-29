# M20-A08 跨修訂存檔保護

此修正適用於 Estuary 封裝後的開發版本。[原包覆寫案例](M20_ESTUARY_DELTA.md)仍需另選新檔名。

玩家在寫入既有存檔前，於同一個檔案鎖內檢查存檔格式、模擬世界與內容摘要。封裝世界還會比對來源、世界 ID 及修訂。若不一致，玩家保留原檔。CLI 會返回 exit 2、REVISION_CONFLICT，並提示改用其他 --save 檔名。可用 --load old.json --save continued.json 沿用舊存檔內含的世界修訂。原本的 v1 遷移仍要求新目的地。

未指定 --save 時，封裝世界和外部內容的 F5、F9 都使用 island.save.2/worlds/revisions/ 下的同一個槽。檔名取自綁定資料 JSON 陣列的 SHA-256。F9 找不到新槽才會查看既有舊槽，且要求綁定相同。舊槽綁定不符時可用 --load 明確開啟舊進度。沒有綁定的內建島嶼維持原路徑。

## 隔離驗收

對照組為 Causeway 與 Estuary 的已解開玩家目錄。所有檢查都使用暫存副本，替換 Estuary 副本的原生玩家及其清單記錄，再以原始世界檔執行。測試前後比對兩組原始清單與原始玩家的摘要。這些結果只代表增量開發版本，已發行或已凍結的程式未改變。

本次使用 Causeway、Estuary 的三世界資料及另編譯的開發版程式。兩組資料的 gate、lamp、coast 必須分別具有不同修訂，腳本會檢查此先決條件。

    python -B scripts/check_m20_revision_slots.py <previous-player-dir> <current-player-dir> <candidate-binary>

- Windows、Linux 分別測試 gate、lamp、coast。先從 Causeway 玩到 tick 1400，以新版同 ID 新修訂重用同路徑，或由異世界重用時皆拒寫。原始存檔逐位元未變。
- 三個世界都允許在同修訂內正常覆寫，也能載入舊存檔續玩到 tick 5207，另存到新檔或覆寫同修訂的舊檔副本，世界綁定保持原值。
- Windows 原生隱藏視窗和 Linux SDL dummy 假顯示驅動均分別測試三個世界。F9 拒絕不匹配的舊槽，F5 寫到對應新槽且保留舊槽，F9 可讀新槽，缺新槽時 F9 可讀同修訂舊槽。
- Windows 只對測試子程序發送視窗訊息。Linux 另以測試連結器在幀邊界呼叫 SDL_PushEvent，從成功載入時的視窗標題更新與檔案內容判斷結果。沒有測試實體鍵盤或顯示卡，沒有新增 v1 遷移測試。


## 重跑 F5、F9

Windows 在上述命令末尾加入 `--quick`。Linux 需以相同已建置 Ninja 目錄內的玩家物件另行連結測試程式。若編譯器無法直接找到 SDL2 標頭，連結時可重複指定 `--include <include-dir>`。

    python3 -B scripts/link_m20_revision_events.py <build-dir> <unused-test-output>
    python3 -B scripts/check_m20_revision_slots.py <previous-player-dir> <current-player-dir> <unused-test-output> --quick

[去識別驗收結果](M20_REVISION_SLOTS.json) 記錄來源清單、程式與測試摘要。Linux 的 CLI 和 SDL 事件測試使用不同執行檔。每次遊玩產生新的實例，重跑的存檔摘要可能不同。
