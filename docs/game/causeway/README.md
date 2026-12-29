# Causeway 三世界實拍

[玩家指南](../CAUSEWAY_PLAY.md) 提供 Windows 與 Linux 的啟動方式、按鍵及從塔前接手的指令。以下圖片來自 Windows x64 玩家包，保留原始 960 × 540 畫面與遊戲提示。點圖可看原尺寸。

## 從港口辨認燈籠

| 預設海岸 `coast` | 倉庫燈籠 `lamp` |
|---|---|
| [![守塔人站在倉庫前，後方是海港和帆船](coast.png)](coast.png) | [![在守塔人帽簷左側可以看見一盞琥珀色燈籠](lamp.png)](lamp.png) |

越過路障後，燈籠在倉門左側。此時目標仍是倉庫門。開門後提示改為保險絲。

![黃昏時靠近倉門，看見燈籠的黃銅邊框與燈罩](warehouse.png)

## 在燈塔前辨認塔門

`gate` 的港口起點與預設海岸一致。沿海岸公路到塔前下車，會看見藍綠色門扇上的三個鏤空窗。透過窗孔可以看見室內配電盤上的紅色標記。

![雨中的塔前階梯、三窗塔門及兩側定位燈](tower.png)

| 開門前 | 開門後 |
|---|---|
| [![靠近塔門後準星下方出現 E 燈塔門](closed.png)](closed.png) | [![同一位置的門扇已消失，門框與壁燈保留，前方是配電盤](open.png)](open.png) |

## 如何驗證

本次使用原包的 `b3d-player.exe`，在隔離且未切換至前景的 Windows 桌面擷取 12 張畫面。D3D12 回報 NVIDIA GeForce RTX 4060，所有畫面均未回退到其他繪圖後端。測試前後比對封裝清單中每個檔案的長度及 SHA-256，結果一致。圖庫選用其中六張，BMP 無損轉成 PNG 後逐像素核對 RGB。

| 視角 | 世界 | 載入的存檔步數 | 擷取步數 | 遊戲目標 |
|---|---|---:|---:|---|
| 港口 | `coast`、`lamp` | 直接啟動 | 1 | `keeper` |
| 倉庫近景 | `lamp` | 72 | 73 | `warehouse_door` |
| 塔前階梯 | `gate` | 2495 | 2496 | `tower_door` |
| 塔門關閉 | `gate` | 2529 | 2530 | `tower_door` |
| 塔門開啟 | `gate` | 2530 | 2531 | `panel` |

操作由內建規則玩家執行。以不同步數停下來存檔，分別載入並渲染一幀，確認同一位置的門扇、提示與任務目標一起改變。這輪沒有向桌面送出鍵盤或滑鼠事件。以下命令重現開門前的視角，請使用新的存檔及圖片檔名。

```powershell
.\b3d-player.exe --world gate --headless --ticks 2529 --save "$HOME\tower-closed.json"
.\b3d-player.exe --load "$HOME\tower-closed.json" --backend d3d12 --frames 1 --capture "$HOME\tower-closed.bmp"
```

第一行停在途中，會回報 `tick_budget`。確認 `saved = true` 後再執行第二行。改為 2530 步並換新檔名即可看到開門後的畫面。若只想看港口，直接執行下列指令。

```powershell
.\b3d-player.exe --world lamp --backend d3d12 --frames 1 --capture "$HOME\harbor-lamp.bmp"
```

### 畫面差異

比較 960 像素全寬、從第 80 列到第 449 列的區域，以避開頂部與底部資訊列。任一 RGB 通道的 8 位元數值相差至少 20 即計入。數量包含區域內的互動提示，不能直接當作物件面積。

| 比較 | 變化像素 |
|---|---:|
| `lamp` 與 `coast` 的港口起點 | 1,705 |
| `lamp` 與 `coast` 的倉庫近景 | 28,203 |
| `lamp` 開倉門前後 | 355,012 |
| `gate` 與 `coast` 的塔前階梯 | 63,191 |
| `gate` 開塔門前後 | 129,770 |

[實測記錄](captures.json) 含本輪封裝索引、玩家執行檔、原生 BMP 及收錄 PNG 的摘要。紀錄名稱末尾為存檔步數，0 表示直接啟動。預設啟動、`--world coast` 與 `--world gate` 的港口首幀 BMP 摘要完全相同。
