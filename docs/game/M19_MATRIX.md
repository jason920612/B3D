# M19-A05　跨世界、跨種子試玩

只改動 `game/src/memory.cpp` 時，可另選[完整宿主的記憶體研究驗證](M19_FULL.md)，追加保留案例、雙版本反例與程序配對量測。

原有 `lighthouse_route_v1` 使用內建燈塔路線。在僅有 assets、physics、play、trial 的無視窗宿主中，替換世界與種子仍會沿用相同的門位置及天氣規則。新的 `lighthouse_layout_v1` 保留任務、控制器、角色碰撞與獎勵規則，由世界和種子決定測試環境。

## 從 CLI 執行

使用已建置新版 play 與 trial 的宿主，在初始化的工作空間執行。舊宿主若忽略套件並返回預設場景，裁判會以 `CAPABILITY_UNAVAILABLE` 拒收。

```powershell
python -m b3d schema game.trial.island --json
python -m b3d game trial island orchard --suite-id lighthouse_layout_v1 --seed 11 --workspace $ws --json
```

重建基準與候選並比對全部 18 局時，在 Windows 開發環境執行[來源研究](M19_SOURCE.md)的矩陣模式。這次由腳本建立專用工作空間，不要求使用者先建立一份遊戲。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
python -B scripts/m19_source.py --matrix
python -B scripts/m19_source.py --check-matrix <工作目錄>
```

自行呼叫 `game.research.plan` 時指定 `suite_id=lighthouse_layout_v1`、`worlds=["harbor","orchard"]` 和 `seeds=[7,11,19]`，並保留至少 18 局預算。世界與種子各自不可重複。驗證檢查的是這一批臨時遊戲實例，未執行任意使用者關卡或完整 M12 世界生成。

## 配置與判定

- 對 UTF-8 世界名稱取 SHA-256，首個十六進位數字低於 8 時固定為雨天，其他為晴天。雨天沿用島嶼地面的摩擦設定。對 `世界名稱:十進位種子` 的 UTF-8 位元組取 SHA-256，把前四個十六進位數字解讀為整數，取除以 11 的餘數，再減 5 並乘 0.1 公尺。偏移沿 X 軸疊加到原倉門，範圍為 −0.5 到 0.5 公尺。透過既有門資產綁定處理變換與碰撞範圍。任意種子可能落入同一檔位，因此驗收會另比對位置軌跡。
- 每個配置都由基準宿主以規則玩家先完成一局，送出每一步的實際動作給候選，再由候選規則玩家獨立完成一局。逐步核對狀態、輸入、權威事件、檢查點及取樣觀察。比對初始與終局資料時僅移除每局新建的實例識別碼。
- 各局必須依序通過六處檢查點、登上三級階梯、只領取一次獎勵並返港。重驗另查 18 個實例識別碼、六份不同的位置軌跡、兩種天氣、開門時角色與門中心距離、基準及候選執行檔和原始紀錄摘要。
- 固定輸入或閉環出現狀態或決策差異時判失敗。即使所有行為一致，跨領域測量未收齊時仍為 `inconclusive` 及 `eligible=false`。不會改動預覽或穩定通道。

## Windows 本機結果

[驗收摘要](M19_MATRIX.json)記錄各組位置軌跡、基準及候選執行檔和原始資料的 SHA-256。兩份宿主分別由獨立來源副本建立，候選修改記憶體統計清單的預留容量。六組共 18 局、94,215 步，組內逐步狀態和決策一致，每局只領取一次獎勵。六組都在第 119 步開門，當時角色 X 相對門中心相差 0.38 公尺。表中每列的返港步數適用於該列三局。

| 世界 | 種子 | 天氣 | 倉門 X 公尺 | 開門時角色 X 公尺 | 返港步數 |
|---|---:|---|---:|---:|---:|
| harbor | 7 | 晴 | −6.8 | −7.18 | 5,200 |
| harbor | 11 | 晴 | −7.4 | −7.78 | 5,209 |
| harbor | 19 | 晴 | −7.2 | −7.58 | 5,206 |
| orchard | 7 | 雨 | −7.0 | −7.38 | 5,263 |
| orchard | 11 | 雨 | −6.6 | −6.98 | 5,257 |
| orchard | 19 | 雨 | −7.5 | −7.88 | 5,270 |

### 完整重建與重驗

最新工作目錄為 `.runtime/m19/tmpgfou0vlx`。從建立工作空間到最終來源核對，`--matrix` 完整執行成功。基準、預期編譯失敗與修正後候選分別在隔離目錄建置，每次最多兩個編譯工作。未授權的建置先被拒絕，再確認預期故障日誌指出 `memory.cpp`，最後使用新計畫取得修正版。163 份原始檔案的前後摘要一致，Blender 執行檔和版本鎖未變。

以 `python -B scripts/m19_source.py --check-matrix .runtime/m19/tmpgfou0vlx` 獨立重查建置、證據與六份逐步結果，得到的摘要與 `report.json` 的 `outputs.matrix` 相同。六條位置軌跡和返港步數也與[首輪摘要](M19_MATRIX_53ffa51f.json)一致。跨領域判定仍為 `inconclusive`，未開放切換。

| 本機證據 | SHA-256 |
|---|---|
| `report.json` | `4db125a852056224b184f1bc6f39c28b4865a1af3f2465ea7e01d063221ffa09` |
| `cli.jsonl`（15 筆研究操作） | `f0ae85b8d385111d83464e701d8d4a093599382b562ffb557db4d53e7685384b` |
| `raw-validation-7b195869731f47fe92c12405cb0758e1.json` | `574c057582b060e84162f55270f211644b1e95a79f80f0b863597e45dad536cf` |

### 首輪紀錄

首輪工作目錄為 `.runtime/m19/tmpaniqrczx`。當時原生試玩及 CLI 驗證均完成，啟動時的外層腳本仍只接收單一案例，讀到六組時停止，未生成整體 `report.json`。修正後以 `python -B scripts/m19_source.py --check-matrix .runtime/m19/tmpaniqrczx` 獨立讀取 `cli.jsonl`、原始逐步紀錄及驗證所列所有產物，核對成功。舊版宿主忽略新套件的情形已實測拒絕。用原有單局紀錄的記憶體副本更改閉環位置或固定輸入的裁決，兩種差異均能檢出。

隔離建置及試玩證據均符合驗證摘要。對照 `postcheck.json`，開發中工作樹的 163 份來源有四份與試驗起始快照不同，分別為 `game/cmake/render.cmake` 和 `game/play/` 下的 `frame.cpp`、`frame.hpp` 與 `main.cpp`。原始 `memory.cpp`、Blender 執行檔及版本鎖仍與先前 A05 報告相同。此輪未證明整個工作樹維持不變，未量測效能及畫面，未發行新宿主。
