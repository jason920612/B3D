# Causeway 的海岸、倉庫燈籠與塔門

從解壓後的玩家目錄執行下列指令。Windows 使用 `./b3d-player.exe`。直接開啟玩家會進入原本的海岸。

```bash
./b3d-player --list-worlds --json
./b3d-player --world lamp
./b3d-player --world gate
./b3d-player --world coast --dock
```

| 內容 | 體驗 |
|---|---|
| `coast` | 預設海島。可用 `--dock` 從雨天碼頭出發。 |
| `lamp` | 守塔人身後的倉庫門旁掛著黃銅燈籠。靠近倉庫可看見琥珀燈罩與暖色點光源。 |
| `gate` | 取出保險絲、駕車到燈塔。藍綠塔門上有鏤空窗，門框兩側有定位燈飾。按 E 開門，門扇消失，固定門框和燈飾保留。 |

三種內容都保留 `gameplay_world_id=island` 的「重新點亮燈塔」任務。選項更換場景物件、點光源或互動門幾何。它們共用任務流程和同一套玩法。網路伺服器不會隨玩家選項切換世界。兩個 M8 場景由 Windows、Linux 玩家和編輯器包攜帶，伺服器及 SDK 只記錄所屬發行的世界清單。詳見[玩家入口協議](M20_PLAYER_ENTRY.md)。該協議測試中的預設 `lamp` 是專用測例，Causeway 的入口固定為 `coast`。

## 沿用 Headland 進度

啟動預設海岸後按 F9 即可讀取同一位使用者的舊進度。F5 會更新目前槽位。若希望保留原檔以便回退，可顯式指定兩個不同的檔名。

```bash
./b3d-player --load /path/to/old.json --save /path/to/continued.json
```

讀檔與重播都沿用原來的場景，請勿同時指定 `--world`。Headland 進度沒有後來新增的 `package_world` 欄位，讀取後仍使用內建海島。若需轉換更早的 `island.save.1`，使用 `--migrate-save <舊檔> <新檔>` 保留原檔。

| 平台 | 內建海岸快速存檔 |
|---|---|
| Windows | `%LOCALAPPDATA%\B3D\Island\island.save.2\quicksave.json` |
| Linux | `$XDG_DATA_HOME/b3d/island/island.save.2/quicksave.json`，未設定時採用 `$HOME/.local/share` 作資料根目錄 |

`lamp` 和 `gate` 各自使用同層的 `worlds/<SHA-256(UTF-8 ID)>.json`。在另一個世界指定相同的既有存檔會收到 `REVISION_CONFLICT`。預覽頻道以世界集合區分，三世界集合具有自己的世代、授權與回滾歷史。前版單世界頻道的狀態不會轉移。

## 原始內容與重建

`coast` 沿用 [M10 海島生成器](../../scripts/build_m10_island.py) 及內嵌內容。`lamp`、`gate` 的尺寸、位置、顏色、光源及來源聲明都在[原創幾何配方](../../examples/game/causeway.json)。[產生器](../../scripts/m20_causeway_worlds.py) 由盒體三角面直接生成內含緩衝區的 glTF，沒有外部模型、貼圖或音樂。每個網格採用一種材質，僅門扇綁定 `tower_door`。配方以公尺和 Z 向上記錄，輸出 glTF 時轉為 Y 向上。

產生器只對指定摘要的原創配方使用 `authorized=true` 及 `release=true`，限本機建置與測試。替換配方須重新審核來源，不能由 CLI 參數自行授權任意檔案。這項宣告不涵蓋外部發行權利或第三方依賴。

```bash
python -B scripts/m20_causeway_worlds.py
python -B scripts/m20_causeway_worlds.py --source <snapshot-root> --index <packages/index.json>
python -B -m unittest tests.test_m20_causeway_worlds
```

完整封裝透過 `scripts/m20_candidate.py --causeway-source <snapshot-root>` 把結果寫進全新封裝工作區。使用相同版本的工具和 M8 編譯器。暫存工作區以系統暫存目錄及配方摘要命名，建立時排他鎖定，已存在會拒絕處理。結束時只移除這次建立的暫存工作區。封裝工作區只接收已編譯的資料塊、清單及世界指標。發行場景沒有本機原始檔路徑。

M8 來源版本含絕對路徑。要重現相同 `world_revision` 和 `content_sha256`，必須在同一主機、同一系統暫存根目錄序列執行。比較不同主機時可先核對 `source_sha256`（正規化的配方）、`gltf_sha256`（原始 glTF 位元組）及 `scene_sha256`（去除 `_b3d_world` 身份繫結的編譯場景）。驗證既有發行索引仍會完整核對版本與內容摘要，不能拿場景摘要代替。

## 驗收範圍

以下命令只適用於已核對可信來源並解開的前後兩版玩家。輸入為各自含玩家執行檔和清單的目錄，工作目錄必須尚不存在。Linux 請選原生檔案系統的私人目錄。Windows 加入 `--hotkeys` 可另以隱藏軟體視窗測試真實 F9、F5。測試期間使用獨立的使用者資料目錄。

```bash
python -B scripts/check_m20_causeway.py --previous <headland-player> --current <causeway-player> --work <new-output>
```

檢查會比對各包檔案、儲存逐步軌跡並輸出 `worlds.json`。每步按順序把十六進位玩法摘要轉為位元組再計算 SHA-256。純內嵌海岸的封裝版本可能隨玩家或伺服器重建而變，存檔、回放首列及新遊戲 CLI 仍保存該身份。只有合法三欄 `embedded/coast`、`manifest_digest=builtin` 且沒有外部內容的情況，玩法摘要才略過這筆封裝標記。修改任一 M8 身份或在海岸標記中增加欄位仍會令回放失敗。

Windows 軟體版隔離測試已以 Headland 為前版。兩版海岸 5,207 步的有序摘要相同，終態均為 `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5`。燈籠和塔門各 5,207 步、雨天碼頭 5,602 步均領取一次獎勵後返回。前版及三個新世界的完整回放均成功。舊檔從 1,100 步繼續至 1,103 步，顯式指定新檔時原檔未變。另於獨立的預設路徑實測 F9 讀入 1,100 步進度，再用 F5 儲存。這次測試只涵蓋 Windows 軟體玩家，完整八包須另以實際候選重新驗收。
