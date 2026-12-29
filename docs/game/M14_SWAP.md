# M14-A05　替換 NPC 避障評分策略

若想先讓 AI 修改評分函式，可改用 [M19 離線研究套件](M19_SCORER_KIT.md)和[範例](../../examples/scorer/README.md)。套件會在獨立宿主比較兩份實作。以下介紹完整開發樹中的啟用方式，以及如何讓兩個實例在同一宿主上選用不同的已連結策略。

在同一個原生宿主裡，可以讓不同實例各自使用內建的 `sample.v1`、`cautious.v1` 或另外編譯的 `clearance.v1`。新策略提高過度靠近障礙物的代價，仍由宿主判斷可行速度、處理通行權並交給 M9 掃掠。這裡替換的是 [M14](M14.md) 的轉向評分環節，未替換感知、尋路或碰撞求解。

## 從原始碼建立研究版

使用 Windows x64、Visual Studio 2022 C++ 工具、Windows SDK、CMake 3.25 以上、Ninja 及 Python 3.11 以上。從原始碼根目錄以 PowerShell 執行，為兩個組態選用各自的開發目錄。`B3D_NPC_CLEARANCE` 預設關閉。這次只重建指定目標，既有 Inlet 封裝不變。

```powershell
. ./scripts/build_m6.ps1 -EnvironmentOnly
$on = '.runtime/m14-swap'
$off = '.runtime/m14-swap-off'
cmake -S game -B $on -G Ninja -DB3D_NPC_CLEARANCE=ON
if ($LASTEXITCODE) { throw 'Configure failed' }
./scripts/build_game.ps1 -Headless -Modules npc,physics -BuildDir $on -Target b3d-game,m14_steer_test
cmake -S game -B $off -G Ninja -DB3D_NPC_CLEARANCE=OFF
if ($LASTEXITCODE) { throw 'Configure failed' }
./scripts/build_game.ps1 -Headless -Modules npc,physics -BuildDir $off -Target b3d-game
python -B scripts/check_m14_swap.py --build $on --without-policy $off --output "$on/swap.json"
if ($LASTEXITCODE) { throw 'Acceptance failed' }
```

[驗收程式](../../scripts/check_m14_swap.py)在暫存目錄內啟動本機原生碼，只可使用受信任的建置。輸出檔須尚不存在。下次執行請另取檔名。

AI 可在獲准的獨立工作樹修改 [clearance.cpp](../../game/npc/clearance/clearance.cpp)，保持 [C 介面](../../game/npc/steer_policy.h)的 ABI、量綱及有限非負分數範圍。選配庫只接收數值，無外部指標或回呼。原生庫有宿主程序的權限，請勿連結未受信任的程式碼。修改後可先單獨編譯靜態庫，再重連結宿主與測試程式，重新啟動程序。

```powershell
cmake --build $on --target b3d_npc_clearance
if ($LASTEXITCODE) { throw 'Policy build failed' }
cmake --build $on --target b3d-game m14_steer_test
if ($LASTEXITCODE) { throw 'Link failed' }
```

## 叫用及版本鎖

以下為 `game.crowd.steer` 的原生 CLI 範例，建立獨立目錄。在生產流程應取已審核建置的策略摘要。直接從新編譯的檔案讀取摘要只方便本機實驗。

```powershell
$root = Join-Path $on ([guid]::NewGuid().ToString())
$pin = (Get-Content "$on/swap.json" -Raw | ConvertFrom-Json).candidate.digest
$request = @{
    protocol = '1.0'
    request_id = 'score-1'
    operation = 'game.crowd.steer'
    targets = @('west', 'east')
    parameters = @{
        tick = 1
        steer_module = 'clearance.v1'
        steer_module_sha256 = $pin
        agents = @(
            @{ entity_id = 'walker'
               position_m = @(0,0,0)
               velocity_mps = @(4,0,0)
               desired_mps = @(4,0,0)
               acceleration_mps2 = 240
               turn_radps = 190 }
            @{ entity_id = 'van'
               kind = 'vehicle'
               position_m = @(1.5,0.7,0) }
        )
    }
}
$request | ConvertTo-Json -Depth 8 -Compress | & "$on/b3d-game.exe" --root $root
```

`game.npc.step` 也能指定相同兩欄。每個實例輸出的 `registration` 列出策略、平台、授權、狀態版本與重播範圍。來源鎖為以下 UTF-8 字串的 SHA-256，冒號是分隔符，兩份檔案以原始位元組各自計算小寫十六進位摘要。

```text
clearance.v1:<steer_policy.h 的 SHA-256>:<clearance.cpp 的 SHA-256>:windows-x64
```

`steer_module_sha256` 核對來源鎖，`registration.binary_sha256` 另外記錄連結時的靜態庫摘要。恢復時兩者都必須吻合，省略參數不會放寬核對。缺件時應取回原建置，或從切換前的原快照另開時間線。切換新編譯的程式需重連結。CLI 僅在已連結的策略之間切換，不接受任意檔案路徑。

## 本機實測

[Windows 驗收紀錄](M14_SWAP.json)保留宿主、靜態庫、測試程式、來源、各步狀態與橋面軌跡摘要。[Linux 建置與跨平台對照](M14_SWAP_LINUX.md)另驗證了三種策略的過橋順序和掃掠紀錄。兩平台的外部評分器各自綁定編譯版本，請勿互換其回復點。

- 行人以 4 m/s 朝前方移動，車輛位於 (1.5, 0.7, 0) 公尺。兩個內建策略皆直行，外部策略改選 (3.602, −1.740, 0) m/s，約向右轉 0.45 rad。新程序以反序輸入仍產生相同速度，切回內建策略後恢復直行。
- 六名守衛分別使用 1 與 4 個工作者。第 5 步切換，12 步均比對完整實例及回應，僅排除工作者數與目標名稱。每一步都另啟程序讀回。從第 4 步的原檔副本另開時間線，接著 8 步與未切換對照組一致，末步實例檔逐位元相符。這項回退由驗收程式複製已提交的獨立 NPC 檔案，不涉及正式通道。
- 未登記的策略、錯誤的請求摘要，以及副本上改動的狀態版本、來源鎖與靜態庫鎖均回傳 `CAPABILITY_UNAVAILABLE`，拒絕前後檔案不變。關閉選配的宿主拒絕載入外部策略，也拒絕在已鎖定外部策略的實例上逕改回內建策略。原內建實例仍能繼續至第 5 步。空實例同樣保留策略鎖，關閉選配時無法讀回，原宿主可繼續至第 2 步。
- 三種策略各執行雙向 40 人過橋。第 26 至 425 步封路，其中 65 步橋內持有者的租期已過。各組均在第 7,200 步完成，共 7,199 次掃掠。原生測試另將輸入反序比對。驗收程式逐步核對持有者、支撐物、通道範圍、掃掠位移及阻擋期間停步。

本項驗收限開發機上同建置重播，未評定 S1 效能、跨平台一致性、任意第三方程式碼的隔離或正式發行資格。
