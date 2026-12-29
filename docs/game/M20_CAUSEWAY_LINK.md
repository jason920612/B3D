# Causeway 原包玩家配對與多世界驗收

**既有採集包和可攜 fleet 工具可以直接搭配 Causeway，不需重新打包。** 本次取用原始 `server` 包內的 `b3d-server`、`player` 包內的 `b3d-client`、`B3D-M20-field-plus-1c463ea0.zip` 內的配對採集程式及已封裝的兩個 fleet ZIP。開發驗收器以 Python 啟動，實際玩家、專服及可攜 fleet 工具不依賴現場安裝 Python 或 Blender。

[Windows x64 紀錄](M20_CAUSEWAY_LINK_WINDOWS.json) 與 [Ubuntu WSL2 x64 紀錄](M20_CAUSEWAY_LINK_LINUX.json) 各在同一平台以 IPv4 回環重演。未建立外部通道、跨平台連線或實機登記，兩份報告皆為 `rehearsal`，不計入獨立實機或四路異機資格。

| 每個平台的實際操作 | 結果 |
|---|---|
| 玩家授權 | 20 次本機管理請求、17 次玩家請求。拒絕跨世界、跨玩家、未確認基準的操作。離開、撤銷、到期與停服都回收授權。 |
| 原生玩家與專服配對 | 從既有採集 ZIP 載入 `m20_pair_capture.py`，依索引核對兩包及其執行檔。錯版拒絕 1 次，正確加入 1 次。控制世界前進 4 tick 時島嶼仍在 0，島嶼再前進 3 tick 時控制世界仍在 4。三筆輸入均生效。雙端紀錄重播時任務接受事件識別碼相符，最後離開並撤銷。 |
| 可攜多世界 | 從工具 ZIP 解開執行 14 次 CLI，PATH 指向空目錄。65 世界分三組，首次完成 32 項、待續 33 項。續跑和兩次子集合步進後三組分別停在 tick 3、5、7。各操作重送都沒有再派送，原生檢查點不變。五頁共核對 65 項。 |

## 套用 Causeway 版本

[既有可攜工具說明](M20_FLEET_PORTABLE.md) 和 ZIP 的 README 使用 Headland 示範。搭配 Causeway 時選取 Causeway 的 `packages/index.json` 及相鄰原包，用全新的私有資料根，並將範例中的兩個版本值一起更換。請勿覆寫 Headland 資料根。

| 參數 | Causeway 值 |
|---|---|
| `--index-sha256` | `551a545ae567ecd5b21db672d2e95d3fa7d2b63ab61e8215816ae3d4b93bb727` |
| `--expected-release-id` | `b9b07bbf5993c8562b40c2c5a974555465e613c74bce363b15516a448e8e4df1` |

## 重新驗收

使用 Python 3.11 以上版本，在兩平台各自從專案根目錄執行一次，將最後一個參數替換成尚未存在的輸出檔名。Linux 請使用支援私有權限及執行檔的暫存目錄。

```text
python -I -B scripts/check_m20_causeway_link.py .runtime/m20/causeway/packages/index.json dist/B3D-M20-field-plus-1c463ea0.zip dist/B3D-M20-fleet-9a535727 local-check.json
```

驗收器固定索引、採集 ZIP 與 fleet 清單的 SHA-256。兩端各自建立臨時合成身分，僅在執行期間保留原始請求、授權與雙端軌跡。報告記錄包及程式摘要、回環範圍和核對結果，不含密鑰、端點或機器身分。操作細節見[原生玩家連線](M15_PLAYER_LINK.md)。
