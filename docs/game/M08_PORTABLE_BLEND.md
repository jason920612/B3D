# M08-A04　攜出含相對貼圖的 Blender 場景

[實測摘要](M08_PORTABLE_BLEND.json)記錄同一份 `quay.blend` 複製到兩個目錄後的編譯結果。兩邊都從空工作空間開始，第二個路徑包含中文和空格。Blender 4.5.18 LTS 重開原件，確認影像仍由 `//maps/cloth.png` 讀取，並未嵌入原件。場景有兩個獨立網格，布面使用這張貼圖，繫纜柱使用無貼圖的漆料。所有識別均由自建場景指定。

兩次匯入的本機修訂和打包副本摘要都不同。用相同引擎、來源資產名、世界、品質和平台，開啟 `portable` 與 `release` 後，兩次完整編譯的七個資料塊和世界清單逐位元相同。下表為摘要前八碼。

| 產物 | 本機修訂 | 打包副本 | 可攜來源 | 貼圖 | 世界清單 |
|---|---|---|---|---|---|
| 原位置 `old` | `5e4a70cb` | `191d8cd7` | `a9e0c999` | `9a73cd5b` | `a6354727` |
| 異地副本 `moved` | `bb756a06` | `e1f06a3c` | `a9e0c999` | `9a73cd5b` | `a6354727` |
| 僅更換貼圖 `updated` | `e4675098` | `38c8dbdc` | `3e405b62` | `f0127635` | `5ff08cf6` |

## 變更與失敗如何驗證

- 在第二份工作空間換掉外部 PNG，保留 `.blend` 原始位元和貼圖名稱。新一輪編譯中，`weave` 及引用它的 `cloth` 回報 `new_input`。兩份網格、兩個節點和未用貼圖的 `paint` 均為 `verified_hit`。檢查器另比對這五個塊的摘要，並由新包解出影像核對實際 PNG。
- 另以獨立 CLI 程序，分別按前後本機修訂執行 `game.asset.inspect`。兩次均能取回對應的影像內容、打包副本摘要和反向世界引用。舊版仍指向舊圖。
- 在第一份工作空間另試同一張新貼圖。只在這次隔離程序中注入寫入故障，於攜出目錄的暫存塊完成寫入後反轉一個位元。實際編譯器讀回時回覆 `INTEGRITY_ERROR`，指出受損塊 `e2b442dd`。沒有建立 `broken/`，沒有登記新的反向引用，世界指標保持 `a6354727`。故障只影響攜出階段的私人副本，沒有破壞已發布包或共用快取。

## 重現

在專案根目錄使用已安裝 Pillow 的 Python 和可信任的 Blender 4.5。測試會建立新目錄及自建場景，不操作既有專案。

```powershell
python -B -X utf8 scripts/check_m8_portable_blend.py --blender .runtime/blender/blender.exe
```

[檢查器](../../scripts/check_m8_portable_blend.py)首行印出本次輸出目錄。查看 `report.json`、`create.log`、`cli.jsonl` 與三份攜出目錄各自的 `assets/`。除了隔離的故障注入呼叫，匯入、編譯和讀回均使用外部程序的公開 CLI。世界為 `blend-lamp`，參數為 `quality=full`、`platform=windows-x64`。每次重新執行都會以 Blender 重新儲存一個原件，因此應比較同次執行的各份副本。再跑一次時，原件摘要確實改變，三份輸出各自的資料塊仍與前次一致。

同一組 `old` 與 `updated` 已交給[原生玩家驗收](M08_PORTABLE_NATIVE.md)。該結果另外記錄不帶 Blender 的 Windows 與 Linux 執行路徑。
