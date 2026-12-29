# M09-A07　可替換接觸解算器

透過 `game.physics.configure` 的 `backend` 建立或還原實例。選擇 `block` 後，回應的 `capabilities.solver_id` 為 `block.ldlt.1`。預設值仍是 `sweep`。同一呼叫者可在不同實例並存使用三種設定。

| 選項 | 候選對 | 接觸解算 | 暖啟動 |
| --- | --- | --- | --- |
| `sweep` | X 軸掃掠 | `projected.sor.1` 逐列投影 | 有條件使用支撐衝量 |
| `reference` | 全配對 | `projected.sor.1` 逐列投影 | 同上 |
| `block` | X 軸掃掠 | `block.ldlt.1` 動態島聯解 | 停用 |

三者共用幾何近相、CCD、控制器、關節投影列、固定 60 Hz、事件、睡眠與每島能量檢查。近相碰撞與關節沒有獨立的第三方實作。跨後端還原會保留位置、速度、接觸生命週期與歷史事件，清除累積衝量及前一解算器的統計，回傳 `backend_change`。保持同一後端還原則保留原始狀態。每個 tick 的摘要含後端及數值統計，不含時鐘量測。只在同建置、同後端、同初態與相同輸入下比較逐步摘要。

## 解法與失敗界線

以動態物體連通性分島，共用固定地面不會合併獨立物體。每島按剛體 ID 排序，組裝法向矩陣 `W = J M⁻¹ Jᵀ`，包含接觸點力臂和當下的世界逆慣量。活動集合用 LDLᵀ 分解，移除負衝量列，加入仍在閉合的列。接著對每個接觸以兩個正交切向解 `(K + αI)t = −v`，在滑動時二分搜尋 α 使 `|t| = μλ`。交替更新法向、切向及關節，再用最後速度共同驗收。

- 單島每次解算最多 128 個接觸列。超出回報 `RESOURCE_EXHAUSTED`。不同島分別計數。
- `iterations` 限制外輪及每次法向活動集合的求解次數。秩不足、超額增能或未收斂回報 `EXECUTION_FAILED`，原因為 `PHYSICS_UNRESOLVED`。不重試其他解算器，失敗不提交這次請求的步進。
- 成功時 `stats` 記錄分解次數、活動列增減、每島最大列數、外輪數與最大殘差。法向速度、錨點相對速度、關節角速度及切向衝量固定點誤差上限均為各自 SI 單位的 1e−9。摩擦圓超額上限 1e−10 N·s，法向互補積上限 1e−8 J。逐島能量條件沿用 [M09-A01](M09_ENERGY.md)。

## 重現

用啟用 physics 模組的 Release 版，設定 `B3D_M9_EXE` 為執行檔的完整路徑，設定 `M9_BACKEND=block`。在專案根執行下列指令，輸出目錄須為新路徑。Windows 取得宿主記憶體峰值需 psutil，影片需 Pillow 與 ffmpeg。

```sh
python -B -m unittest discover -s tests -p "test_m9*.py" -v
python -B scripts/m9_rotation.py
python -B scripts/m9_rotation_dynamic.py --output .runtime/block-spin
python -B scripts/m9_block_route.py --output .runtime/block-drive
python -B scripts/m9_block_video.py .runtime/block-drive/block.json .runtime/block-drive/block.mp4 --fps 30
```

[獨立解析案例](../../tests/test_m9_block.py) 涵蓋三球塑性及彈性、60° 楔形牆、非等向摩擦、重合邊界、單島與多島上限、預算與切換。其餘 [M09 測項](M09.md) 用環境指定預設解算器，顯式的跨後端迴圈也包含 block。

[路線驗收](../../scripts/m9_block_route.py) 保留 JSONL 原始協議、全歷史、報告及 30／60 Hz SVG。路線按 634 步重播，第 84 步建立同後端與跨後端副本，預先取消原副本的一次請求，驗證修訂保持不變。影片從實際提交的 X、Z 位置製作示意圖。兩種更新率屬離線取樣，未量測實體螢幕或 GPU。

[原生驗收摘要](M09_BLOCK.json) 中，`step_us` 為逐步經過時間，Linux `cpu_step_us` 取執行緒 CPU 時鐘，Windows `thread_cycles` 為執行緒週期數。統計包含取得當步命令與物理更新，排除回放摘要及存檔。峰值為首份實例完成 634 步時的宿主高水位，並非單獨求解器配置量。測量期間其他程序可能在執行，無效能排名主張。
