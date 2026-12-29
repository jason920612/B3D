# M07 原生渲染驗收

依 [M07 驗收條件](M07.md#驗收與證據)，本頁記錄 Windows x64、NVIDIA GeForce RTX 4060 的功能驗收。這台機器的顯示卡與 G1 不同，效能量測另見 [A06 報告](M07_BENCH.md)。

**A01–A05 在同一份全模組建置的兩個後端均通過。** Vulkan 驗證層與 D3D12 偵錯層均已啟用。逐筆檢查每個後端的 269 個獨立離屏讀回與 366 筆視窗回覆，全部回報 `debug=true`、`validation_errors=0`。冪等重送未重複計數。

## 224 位元組燈光常數回歸

以全模組建置的獨立副本重跑雙後端 A01–A05，兩個後端均已啟用偵錯或驗證層，全部通過且回報 0 個驗證錯誤。沿用原有測試及判定條件。`graph7_test` 確認無效圖零提交，錯誤擁有者、種類、槽位、裝置世代與過期 fence 均遭拒絕。

| 版本項目 | 摘要 |
|---|---|
| 宿主 SHA-256 | `615ce58203115cbdca3e24cf2d596e77f47860f920c4f5675ba1ce48f137d4d2` |
| 內建 `shader_digest` | `de50d50d2062ed45449ab01376bea228e5a92186b87496def2c5a8e8f231603a` |

`lampPosition` 與 `lampIntensity` 各為 64 位元組矩陣，分別自偏移 96、160 開始。另在獨立候選中交換兩者，SPIR-V 和 DXIL 均回報 `VSMain reflection mismatch: Constants offset/matrix`。失敗後仍使用原著色器。

雙後端共 2,690 個平面逐檔計算 SHA-256，與下方 M20 解壓版相同。另以未設定額外燈光的 `main`、`quad` 相機分別擷取 `unlit` 和 `preview`，雙後端 40 個平面與舊版逐檔相同。這項比對驗證原場景相容性，未評估額外燈光的亮度。

本機證據位於 `.runtime/m7/verification/lighting-224/`。主測試、圖檢查、跨版比對及額外燈光欄位檢查分別記錄於 `report.json`、`graph.json`、`comparison.json` 與 `lamp-check/result.json`。

## M20 Windows 編輯器解壓版回歸

新增玩家顯示分支後，從 `.runtime/m20/walk/離線 測試/windows-x64/editor/.runtime/game/build/` 複製原生宿主、兩個計數器模組及完整 `shaders/`。獨立渲染圖測試另取 `.runtime/game/build/graph7_test.exe`。共 11 個檔案在測試前後均比對來源摘要，未更動解壓版或重新建置宿主。

| 版本項目 | 摘要 |
|---|---|
| 宿主 SHA-256 | `f75b2f8941554db90654d459610f6617c9d6f51ef1f4e93ed3202721bf994c2e` |
| 編輯器內建 `shader_digest` | `80373a729282c0b5a46b57659b6604a358b43a909cb3c1aa7243e58e9a724a9f` |

雙後端開啟驗證層重跑 A01–A05，全數通過，回報 0 個驗證錯誤。每個後端取 269 個獨立成功視角，各五平面，與下方全模組基線逐案比對。**合計 2,690 個平面摘要完全相同。** A04 的相容候選也依切換次序對照。這項回歸涵蓋 M07 觀測輸出，玩家顯示分支的視覺效果另行驗收。

本機證據位於 `.runtime/m7/verification/`。檔案來源與校驗碼見 `m20-source/sources.json`，結果與逐案差異見 `m20-regression/report.json`、`m20-regression/comparison.json`。可用保留的獨立副本重跑並建立新證據目錄。

```powershell
python -X utf8 scripts/verify_m7.py --exe .runtime/m7/verification/m20-source/b3d-game.exe
```

## 全模組基線重現與證據

先產出含測試的原生執行檔，準備 Vulkan 驗證層、Windows Graphics Tools，驗收用 Python 需安裝 Pillow。從原始碼根目錄執行下列命令。A01 會建立原生視窗，A03 另用非互動視窗站。A04 使用建置時鎖定的著色器工具鏈。

```powershell
python -X utf8 scripts/verify_m7.py --exe .runtime/game/build/b3d-game.exe
```

此次執行的原生宿主 SHA-256 為 `a5a9b37e675416f77f060746345618b3d49d04b2bbbe49fcc2b4aae354f2556c`。實測分三組執行，本機摘要為 `.runtime/m7/verification/m07-debug-summary.json`。各組報告與原始證據置於同一驗收目錄下，不隨原始碼分發。

| 參數 | 本機報告 |
|---|---|
| `--case A01 --offscreen` | `dual-debug/report.json`，兩個後端在同一份快照上比對 |
| `--backend vulkan` | `vulkan-final/report.json`，含視窗在內的 A01–A05 |
| `--backend d3d12` | `d3d12-fixed/report.json`，含視窗在內的 A01–A05 |

可用 `--case A02` 或 `--backend vulkan` 縮小範圍。省略 `--out` 時，在 `.runtime/m7/verification/` 下建立新目錄。每次先複製同一組原生執行檔、模組與著色器，每案、每個後端再各建一個獨立世界儲存區。未使用 Blender 程序。

- `report.json` 記錄指令、平台、二進位摘要、是否啟用驗證層、每案結果及失敗堆疊。`selected_checks_passed` 僅代表該次所選檢查。使用 `--offscreen`、`--interactive-batch`、`--no-debug` 或 `--no-d3d-debug` 會縮小驗證範圍。
- `<案號>/<後端>/requests.jsonl` 逐次記錄完整請求、回覆、退出碼及時間。`result.json` 摘要列出檢查結果。`workspace/render/views/<view_id>/manifest.json` 及同目錄五個平面保留渲染鎖與原始輸出。
- `A01/vulkan/backend-difference.png` 為兩個後端使用同一份快照所得的 RGB 絕對差異。各後端 `window-differences/` 為開啟及恢復視窗後相對離屏參照的差異圖。黑色代表三通道完全一致。
- `graph.json` 記錄 `graph7_test.exe` 的獨立結果。它在渲染圖與裝置交界用計數測試裝置檢查無效圖零提交與控制代碼失效，和原生 GPU 擷取分開記錄。

## 實測範圍

| 案號 | 方法與觀察 |
|---|---|
| A01 | 同一快照的 256 × 256 離屏圖逐像素比較，RGBA 最大差異為 0，實例編號全數相同，未排除像素。另用場景尺寸獨立求交，核對 65,132 個位置的編號與深度，此項排除鏡像方塊輪廓旁 404 個像素。每個後端雙視窗各 20 輪，開啟與恢復共 80 張介面合成前讀回，RGB 最大差異為 0，全部 ID 相同。每個後端 40 個視窗關閉後資源帳均歸零。 |
| A02 | 兩個後端三台校正相機讀回視軸深度皆為 4 m，法線誤差皆為 0°。依投影資料和讀回深度換算射線距離，依序為 4.9497474683、5、4 m，皆符合解析值。此輪僅核對解析值，後續[同網格物理查詢](M07_RAYS.md)已以 Foundry 的 M9 射線核對兩個圖形後端。 |
| A03 | 每個後端均在非互動視窗站上完成 64 世界、128 實例、256 視角。四輪每輪皆覆蓋 64 個世界，彩圖摘要各異，1,280 個產物摘要與長度符合清單。雙幀預算下實測同時在途峰值為 1 幀，工作者記帳峰值 11,337,728 位元組。過期摘要、超額、取消、冪等重送均未留下額外發布。指定不存在的 `adapter_id` 後模擬繼續至 tick 2。未在實體無 GPU 機器測試。 |
| A04 | 無效圖的提交計數為零。兩個後端均拒絕欄位錯位、編譯失敗和未授權包含檔。啟用相容候選僅改變彩圖和線性顏色，還原後全部五平面摘要與原版相同。 |
| A05 | 兩個後端各測提交、等待、讀回三階段，分別注入重建成功和失敗。成功僅重建一次，五平面摘要與無故障對照相同。失敗沒有發布新視角。所有分支的前後模擬摘要皆與對照一致。僅測受控故障，未觀測真實驅動程式失效。 |

## D3D12 偵錯層發現的問題

首次測試缺少 Windows Graphics Tools，D3D12 啟用偵錯層回覆 `CAPABILITY_UNAVAILABLE`。另以獨立程式測試 Microsoft.Direct3D.D3D12 1.621.0，從程式的 `D3D12/` 子目錄載入 `D3D12Core.dll` 與 `D3D12SDKLayers.dll`。兩者均回報 SDK 621，`D3D12GetDebugInterface` 仍回傳 `0x887A002D`，詳見 `agility-local/report.json`。Microsoft 規格要求同時具備系統 Graphics Tools 和對應版本的偵錯層。[D3D12 Debug Layer](https://microsoft.github.io/DirectX-Specs/d3d/D3D12Redistributable.html#d3d12-debug-layer)

安裝後以系統偵錯層 10.0.26100.8737 重跑舊版，兩個視窗開啟後首次調整尺寸時宿主退出，結束碼 2173。客戶端收到 `WORKER_LOST`，舊版失敗證據為 `d3d12-debug/report.json`。偵錯訊息 #921 指出仍在使用的資源遭釋放。修正將佇列的 fence 訊號排在 `Present` 後，縮放及關閉前等候完整呈現工作。上方通過結果均來自修正後的新建置。
