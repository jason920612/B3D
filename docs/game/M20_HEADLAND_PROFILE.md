# Headland　海島實測與跨平台接手

[玩家指南](HEADLAND_PLAY.md) · [原包建置](M20_HEADLAND_BUILD.md) · [兩端存檔](M20_HEADLAND_PROFILE.json) · [回放與路線](M20_HEADLAND_REPLAY.json) · [街屋碰撞](M20_HEADLAND_CITY.json)

Windows x64 及同機 Ubuntu WSL2 上的原封玩家，均回報 `island.content_sha256=e3f438c2f8c1de12fa8ad3a17ddcb5402128d4ca113cbf39b5d3e899cbadf261`。已逐平台核對六份原件的摘要、任務綁定及道路碰撞範圍，與[凍結來源](M20_HEADLAND_SOURCE.json)中的編譯器重新計算的 77 節點地圖相符。玩家使用包內建置的地圖，未向程式傳入外部顯示層。

## 雨天碼頭到燈塔

兩端由規則玩家獨立完成 5,602 步，互換輸入後再分別以無視窗模式完整重播。逐步核對位置、動作、事件、任務階段、獎勵、玩法摘要及物理效果。每次都只領到一次獎勵。以下為本輪固定配置的模擬步數。

| 檢查點 | 觀察結果 |
|---|---|
| 倉庫外 | 第 262 步木柵破裂，第 282 步穿過破口，第 516 步浮標升起。 |
| 去程 | 第 517 步上車，在第 1,508、1,655、2,362 步分別跨過 x = 256、300、512 公尺。 |
| 登塔 | 足底依序在第 2,894、2,908、2,917 步到達 0.2、0.4、0.6 公尺，期間有地面支撐。第 2,895 步開門，第 3,182 步恢復供電。 |
| 回程 | 第 3,278 步重新上車，第 3,708、4,415、4,561 步依序跨過 x = 512、300、256 公尺，最後回到港口下車。 |

兩段駕車都通過 60 個十公尺區段，未中途受阻或失去接地。每步最大位移約 0.301 公尺。來回行程沿同一條中央線，未驗證所有偏離線路的碰撞組合。路面以單一長 600 公尺、寬 6 公尺的碰撞盒承載 60 段顯示網格。

## 進城碰撞

另從 Linux 玩家及編輯器原包建立獨立場次。透過 579 筆原生 CLI 請求，查詢 60 個路段及 10 棟街屋的生成鍵與碰撞盒，開車到西區第一棟街屋，再由 CLI 控制角色下車、轉向、行走和跳躍。未直接改動角色位置。

1. 實際踩煞車後在 x = 299.905 公尺停車。角色下車並對準藍牆。第 1,522 步由同版玩家以軟體後端讀出靜態畫面，確認面前是藍色街屋。
2. 步行至 y = 34.62 公尺被道路護欄擋下。角色跳過護欄，第 1,577 步足底高度約 1.232 公尺，y 已超過 36 公尺。
3. 第一棟街屋的中心 y = 46 公尺、寬 8 公尺，牆面在 y = 42 公尺。第 1,697 步角色停在 y = 41.70 公尺，符合半徑 0.30 公尺的膠囊碰撞。往反方向行走 15 步後退至 y = 40.70 公尺，阻擋解除。

## 雙鏡頭畫面

Windows RTX 4060 以 D3D12 回放 Linux 的輸入記錄。主、副鏡頭各繪製 990 幀，未降級。錄製範圍設定為前 3,500 步，實際保留 601 張原生 BMP，從第 1 步至第 3,498 步。回放繼續至第 5,602 步。這是繪圖驗收，未量測或推估正常執行的幀率。

已目視檢查第 270 步的木柵缺口、第 1,562 步的藍色街屋與公路、第 2,597 步的近距塔身、第 2,877 步的階梯及第 3,402 步的返港提示。副鏡頭會依情境切換，登塔期間顯示守塔人。另抽查以下畫面。修復當步驗證的是配電盤、任務文字、保險絲及獎勵，畫面未同時拍到塔頂的燈。

| 步數 | 畫面 | 原始 BMP 的 SHA-256 |
|---|---|---|
| 2,502 | 車輛前方的完整紅白燈塔 | `8ac3425058a0a1d14a14ab2b45367cd2d61b311e0bb434dd0e8d1a182ee06486` |
| 3,176 | 配電盤紅色、維修 95%、保險絲 1、獎勵 0 | `ed6d33414f49e0d4e52a093cbcbcdf422f39a86a82486c0dba3b6b3d37e53b51` |
| 3,182 | 配電盤亮起、燈塔已復電、保險絲 0、獎勵 1 | `9bfc3309f818cd3dcde83bd97d62fa1409232814c12b339c3cb91662f4475a90` |

## 存檔及系統邊界

在第 2,800 步駕車中各存一份進度，分別於新的使用者目錄讀回自己及另一端的副本。兩端直跑、各自續玩、跨平台接手，另加 Linux 最小環境重開，共七次均在第 5,602 步返港。原檔和各自副本的摘要保持不變。兩端原始存檔仍有實例 ID、髮束綁定浮點末位及內部校驗值差異，與[前版紀錄](M20_SEAWALL_PROFILE.md)相同。

隔離測試另核對 15 份玩家日誌、三張預設燈塔路線擷取及六個進度檔。Linux 最小環境掛入 48 份系統庫，實際追蹤的 47 份執行映射都在其中。WSL 的 Vulkan 使用軟體渲染，Windows 仍使用原帳戶。這些結論不涵蓋乾淨實機、獨立 Linux 顯示卡或不同主機的網路連線。

## 重驗

先準備[雙平台 QA](M20_QA.md)的兩份 trace 報告與[隔離玩家驗收](M20_DOCK_PROFILE.md#重驗)，將候選路徑改為 `headland`，設定本版可信索引摘要 `8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975`。以下沿用本機目錄結構，每輪請選新名稱。Windows PowerShell 7 從專案根目錄建立本輪地圖參照。

```powershell
$map = '.runtime/m20/headland-map.json'
if (Test-Path -LiteralPath $map) { throw 'Use a new output file' }
python -I -B .runtime/m20/headland-build/source/scripts/build_m10_island.py --check | Set-Content -Encoding utf8NoBOM -LiteralPath $map
if ($LASTEXITCODE) { throw 'Map check failed' }
```

按[雙向回放命令](M20_SEAWALL_PROFILE.md#重驗)執行以下調整。

- 兩端原封玩家都用本版路徑與摘要，錄製、交換、視窗及彙整命令都追加 `--island .runtime/m20/headland-map.json`。請預留至少 2 GB 畫面記錄空間。彙整時將 `--profile` 指向本輪隔離摘要。
- 這次 Windows 原始碼頭檔在 `.runtime/m20/headland-{profile,exchange,record,replay}-win`，雙視角檔在 `.runtime/m20/headland-split2-win/film/`。第一次展開雙鏡頭專用玩家時 Windows 拒絕重新命名暫存目錄，未啟動遊戲。另用新目錄重新由同一索引驗證解壓後通過。
- Ubuntu 原始碼頭檔在 `$HOME/headland-{profile,exchange,record,replay}-linux`。另從 WSL 內同一工作樹執行[藍牆檢查](../../scripts/m20_city_walk.py)。本次完整紀錄在 `$HOME/headland-city3-linux`，報告只列出移除個人路徑後的摘要。

```bash
python3 -B scripts/m20_city_walk.py .runtime/m20/headland/packages/index.json \
  --index-sha256 8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975 \
  --island .runtime/m20/headland-map.json --output "$HOME/headland-city-new"
```
