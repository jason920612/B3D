# Breakwater 原生建置與封裝

這組候選從 [Tide](M20_TIDE.md) 延續 Windows 和 Linux 各四個獨立產品。兩端的編輯器、玩家、專服、多人客戶端、SDK 和正式安裝器都從新的原生快照建置。沿用的檔案只有 Windows 編輯器的 Python 執行環境和 Linux 編輯器的 shell 啟動器，匯入前會按已驗證的 Tide 索引核對。這份說明用於開發機本機重建，不包含正式簽署或上傳。

## 本機結果

[本機整合摘要](M20_BREAKWATER_INTEGRATION.json)列出八個封裝、專服、連線工具、編輯器宿主、SDK、安裝器與原始證據的摘要。原始資料保存在 `.runtime/m20/breakwater/`，建置記錄和輸入清單分別在同層的 `breakwater-build/` 與 `breakwater-input/`。使用者可從[試玩指南](BREAKWATER_PLAY.md)開始。從 Tide 升級的存檔和更新器另見[更新驗收](M20_BREAKWATER_UPDATE.md)。

| 資料 | 識別值 |
|---|---|
| 發行 ID | `0816f1cf73d906201f0101b6bfb90083d90dbf819adab253546630b16a751147` |
| `packages/index.json` SHA-256 | `7aae172ad5aca28e1a286e57de5a90b51c22a7d0bd92da0ce3af112323d16879` |
| 485 筆輸入的 `snapshot.json` SHA-256 | `2321a4e3ccc1fcfdebe0755741d7b2dc416a0fdcd474c0445431930a1c4f9735` |
| `rebuilt.json` SHA-256 | `7b822bfc2a0011c8d5de4c2fdea9051a3ba1b59de6006444552a8fedb2b3195a` |

Windows 21 項與 Linux 23 項產品命令通過。預設燈塔任務在兩端都能從第 300 步存檔續玩至第 5,207 步返港，終態摘要和逐步回放一致。編輯器從各自的解壓目錄執行試玩，harbor 的種子 7、11、19 分別在第 5,200、5,209、5,206 步返港，orchard 在第 5,263、5,257、5,270 步返港。逐組位置軌跡的 SHA-256 在兩平台完全一致。各平台玩家均可發現 `--dock`。另見[骨架蒙皮](M13_SKIN_RENDER.md)及[骨架與硬體陰影](M16_SKIN_DXR.md)。

兩端專服都通過雙城和客戶端拒絕測試，角色與事件摘要一致。Windows、Linux 各自作為服務端或玩家的四種配對都能連線。兩端新專服的 `simulation_digest` 是 `069c9b92c77a0b9623d82764244cfcb34b0e06161bd61a81e925ceaef82cb9a9`，和 Tide 的模擬契約不同，部署時應成對更新專服及玩家連線工具，不可將舊場次直接交給新專服。

兩端 SDK 各九條測試命令通過。重編後 SDK 的十個產品檔中只有說明文件 `docs/M20_SDK.md` 與 Tide 不同。Windows 新安裝器的 SHA-256 前八碼為 `0e4a8cf5`，Linux 重編後為 `27f24e97`，Linux 與 Tide 檔案相同。八包各自從相同產品檔案重新封裝兩次，逐位元相同。這個比對使用同一組編譯產物，未量測第二次完整原生建置的可重現性。

## 建置設定

| 元件 | Windows x64 | Linux x64 |
|---|---|---|
| 編輯器、玩家 | MSVC、Vulkan SDK、DXC，啟用 all、B3D_RENDER、B3D_ADVANCED_DXR | Ubuntu、Clang、SDL2、Vulkan、GdkPixbuf，啟用 assets、physics、play、npc、lighting、trial、animation、effects |
| 著色器 | 封裝 DXIL 和 SPIR-V 頂點與像素程式，另核對兩種格式的內嵌蒙皮計算程式及 DXR 日光程式 | 封裝 SPIR-V 頂點與像素程式。骨架運算走 CPU |
| 專服、多人客戶端 | 另開 B3D_SERVER_ONLY 編譯目錄 | 另開 B3D_SERVER_ONLY 編譯目錄 |
| SDK 與安裝器 | 分開建置 Release，SDK 使用 Win64 ABI 1 | 分開建置 Release，SDK 使用 System V AMD64 ABI 1 |

SDK 由 CMake 的 `sdk` 元件安裝，核對其執行檔、靜態庫、兩份標頭、三份範例來源、兩份 SDK 說明和 nlohmann 授權，共十份檔案。正式安裝器須有 `B3D_INSTALL_FAULT_TEST=OFF`，並從實際執行檔查得 `test_build=false`。每平台四包都要帶同一個正式安裝器。另建的故障注入程式放在單獨目錄，不是封裝輸入。

## 從工作樹重建

先依[本機候選指南](M20_LOCAL.md)備好 Windows 開發工具及 Ubuntu 工具鏈。下列操作需從專案根目錄執行，保留前版的 `.runtime/m20/tide/packages/` 和 `.runtime/m20/tide-input/`。請指定全新英數名稱。Linux 預設 SDL 開發前綴為 `/tmp/b3d-sdl/usr`，可在編譯編輯器時傳入 `--sdl-prefix` 指定另一份完整開發工具。每組建置預設兩個工作。未完成的建置不能進入封裝。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$name = 'breakwater2'
$tool = 'scripts/m20_tide.py'
python -B $tool capture --name $name --profile breakwater
if ($LASTEXITCODE) { throw 'source capture' }
foreach ($step in 'editor','server','support','network') {
    python -B $tool $step --name $name
    if ($LASTEXITCODE) { throw "Windows $step" }
    wsl -d Ubuntu --exec python3 -B $tool $step --name $name
    if ($LASTEXITCODE) { throw "Linux $step" }
}
python -B $tool pack --name $name
if ($LASTEXITCODE) { throw 'pack' }
python -B $tool probe --name $name
if ($LASTEXITCODE) { throw 'Windows probe' }
wsl -d Ubuntu --exec python3 -B $tool probe --name $name
if ($LASTEXITCODE) { throw 'Linux probe' }
foreach ($step in 'cross','archive') {
    python -B $tool $step --name $name
    if ($LASTEXITCODE) { throw $step }
}
python -B scripts/m20_tide_report.py ".runtime/m20/$name" --rebuilt ".runtime/m20/$name-build" --write
```

首次 `capture` 鎖定建置設定及來源檔案。程式只接受相同快照的編輯器、連線工具和安裝工具。新 profile 禁止 `adopt`，不能直接帶入舊專服。重新執行摘要檢查時去掉 `--write`，原始檔案不變。新工作空間的發行識別碼及附件可能不同。

[建置器](../../scripts/m20_tide.py)使用[獨立原生工具建置](../../scripts/m20_native_support.py)核對兩平台輸入，再呼叫原有的 [m20_refresh.py](../../scripts/m20_refresh.py) 和 [m20_candidate.py](../../scripts/m20_candidate.py)。[整合驗收](../../scripts/m20_tide_report.py)比對實際解壓內容、編輯器嵌入的玩家、安裝器、SDK、兩端交握、四種連線配對、雙城、離線回放與[兩世界三種子試玩](../../scripts/m20_editor_trial.py)。圖形測試需另在可用的視窗和實體後端執行。這份整合驗收不能證明指定機種的效能或跨實體主機的網路表現。
