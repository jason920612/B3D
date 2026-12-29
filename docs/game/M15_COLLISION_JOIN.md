# M15-A01　碰撞資料不同時拒絕加入

Inlet 的 Windows 與同機 WSL2 Linux 原包都拒絕了碰撞內容不同的第三端，兩名已加入的玩家仍可移動。[雙平台紀錄](M15_COLLISION_JOIN.json)保留完整交握、首份可見狀態、外部程序編號、專服相依及實際接觸事件。本項只涵蓋 [M15-A01](M15.md) 的本機部分，仍需無圖形及音訊裝置的 Windows 實機。

## 兩份可用的交握

每個平台各自啟動一個專服。兩個實例的世界 ID 都是 `island`，使用相同的種子、物理設定和建置。唯一改變的模擬輸入是 `dynamic_bodies`。依[網路模擬程式](../../game/network/simulation.cpp)產生的 M9 回復點，兩端共有七顆浮球與兩面擋板，各欄逐項一致。`alternate` 另有半徑 0.25 m、初始位置為 (−5.25, 50, 0) m 的 `buoy-7`。

| 實例 | 動態球數 | 模擬摘要前八碼 | 第三端持八球交握加入 |
|---|---:|---|---|
| island | 7 | `e1f204f8` | `REVISION_CONFLICT` |
| alternate | 8 | `85f27697` | 第 0 步收到並確認基準 |

[檢查程式](../../scripts/check_m15_collision_join.py)從回復點的實際動態球數重算[交握](../../game/network/module.cpp)中的 `simulation_digest`。建置值取自 Inlet 原始建置定義 `B3D_NET_BUILD`，計算方式見[建置規則](../../game/network/module.cmake)。六個交握欄位只有這一項不同。這個協定透過建置及程序化輸入辨識碰撞內容，未直接傳輸每個碰撞形狀。此案例未驗證球數相同、外部幾何檔遭替換的情況。

## 觀察結果

1. 每次呼叫均啟動原包的外部 `b3d-client` 程序。Alice、Bob 先後加入，兩條玩家連線同時存在。兩平台 Alice 的首份可見狀態 SHA-256 均為 `c8367eeb87c3e0ba745e8fdae2c26067f3cc87d4db912dc532d59437b56f9ce6`。
2. Eve 提交 `alternate` 完整交握至 `island`。專服回傳預期與收到的兩個摘要。拒絕前後的回復點 SHA-256 完全相同，角色與帳號只有 Alice、Bob，生成序號和連線數均維持 2。[加入流程](../../game/network/module.cpp)在建立角色之前核對差異。
3. Eve 使用相同交握改連 `alternate`，收到八球基準。Alice 和 Bob 在 `island` 的第 1 步各有一筆移動輸入獲得 `applied`，兩人的 X 座標皆從 −14 m 前進至約 −13.9333 m。
4. 單獨推進 `alternate`。第 155 步額外浮球接觸北牆，Y 速度由 +1.375 變為 −1.375 m/s，法向衝量 2.75 N·s。兩端事件與動作結果均吻合。`island` 維持第 1 步。
5. Windows 專服直接匯入 ADVAPI32、bcrypt、KERNEL32、WS2_32。執行中觀察到 15 個模組，Linux 觀察到 8 個共享物件。取樣時未見受檢的繪圖及音效相依。兩端各用本機 TCP 回環，未測跨主機連線。

## 重現

從專案根目錄執行。需要 Python 3.11 以上、[Inlet 原包及索引](M20_LOCAL.sha256)所在的 `dist/B3D-M20-preview-c2404663/`。Windows 使用可呼叫 `dumpbin` 的 Visual Studio 開發者終端，Linux 需要 `readelf`。下列命令要求 WSL 發行版為 Ubuntu。只驗當前平台時可省略 `--also-wsl`。

```powershell
python -B scripts/check_m15_collision_join.py --also-wsl --output inlet-collision-join.json
```

腳本拒絕覆寫既有輸出。每次使用新暫存目錄，核對包內檔案及執行檔，測後停止實例。程序編號、基準 ID 與含連線資料的回復點摘要可能隨執行改變。報告只保留回復點摘要及指定觀察欄位。
