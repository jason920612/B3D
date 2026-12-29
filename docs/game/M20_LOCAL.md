# M20 本地候選

如需診斷原生程式，建置前可選用[私有符號歸檔](M20_SYMBOLS.md)。符號以產品的 `build_id` 及二進位檔摘要識別，保存在產品目錄以外。

若候選使用 AI 修改過的引擎，可在封裝時提供 `validation_id`，依[研究證據複驗](M20_RESEARCH.md)核對報告與實際編輯器宿主的關聯。研究資格不代表已核准對外發行。

另行封裝的[可攜更新器](M20_UPDATE.md)在[專用建置環境](M20_UPDATER_BUILD.md)產生，原八個產品包不依賴它。

最新圖形修正候選和舊版回退基線見[兩平台八包實測](M20_EVIDENCE.md)。已驗過的安裝器、獨立網路工具及 SDK 可透過 `scripts/m20_refresh.py` 沿用。指定 `--previous` 為平台輸入目錄的上一層，`--windows`、`--linux` 分別指向新的原生玩家及編輯器宿主建置目錄，`--output` 另選新路徑。程式使用新的 Python 編輯器程式和範例，保留舊版未變動的相依檔案。輸出目錄中的 windows 和 linux 目錄可交給下面的封裝指令。

這個流程只產生本機預覽。各包毋須 M5 啟動器。現有候選缺獨立實機確認及正式簽核，仍無法切換 `stable`。另見[本機穩定通道條件](M20_STABLE.md)。所有通道均不對外發行。包內的檔案摘要可發現內容差異，只有透過另一個可信管道取得的索引摘要才可用作本地安裝信任依據。

## 從已建置產品建立發行組

替換安裝器時，同時給 `scripts/m20_refresh.py` 傳入 `--windows-installer <目錄> <SHA256>` 與 `--linux-installer <目錄> <SHA256>`。兩個摘要分別來自已驗證的正式執行檔。工具會核對 Release、故障注入關閉、複製前後摘要，並把實際值寫進 `inputs.json`。兩個參數都省略時沿用前版。另見[中斷復原檢查](M20_FAULT.md)與[獨立重建比對](M20_REBUILD.md)。

每平台準備一個輸入目錄。Windows 可從 `scripts/build_game.ps1` 建置，Linux 從 `game/linux` 配置 CMake。開啟 `release` 模組可建置 `b3d-install` 及 `b3d-sdk`。其餘產品依各章建置，可共用同一建置目錄或將已驗證的檔案放到新的暫存目錄。以下省略 Windows 的 .exe 副檔名。

| 產品 | 必備輸入 | 解壓後入口 |
|---|---|---|
| 共用 | 建置根的 b3d-install，勿啟用故障注入測試選項 | `b3d-install capabilities` |
| player | M10 建置的 b3d-island 和同版 M15 的 b3d-client | `b3d-player --capabilities`、`b3d-client --schema` |
| server | [獨立權威組態](M20_HEADLESS.md)建置的 b3d-server | `b3d-server --schema` |
| sdk | `cmake --install BUILD --component sdk --prefix BUILD/sdk-dist` | `b3d-sdk doctor` |
| editor | `python scripts/package_m18.py --build BUILD` 的 editor-dist，使用全功能試玩時須另給 `--runtime` | `b3d-editor schema game.editor.open` |

兩個 dist 目錄必須由上述安裝或封裝工具產生，不能指向個人工作樹或混入私有內容。Linux editor 依賴系統 Python 3 與 Tk，Windows editor 自帶 Python 與 Tk。Linux player 需 SDL2，原生 Linux 工具需要 OpenSSL 3。每個候選可獨立解壓，包含離線 QUICKSTART.txt。請在對應平台解壓，Linux 要保留 tar 的執行權限。

玩家預設進入離線島嶼。F5、F9 快速存讀，亦可用 `--save` 和 `--load` 指定外部檔案。M15 多人部分使用獨立的 b3d-client CLI，操作方式為 `--root <資料目錄> --request`。平台根目錄可放入從該版伺服器實際取得的預設六欄 `handshake.json`，發行計畫會鎖定各平台的檔案並比較內容。這只固定預設配置，實際連線仍由執行中的伺服器檢查。

```powershell
python scripts/m20_candidate.py .runtime/m20/proof --windows-x64 .runtime/m20/pkg/windows --linux-x64 .runtime/m20/pkg/linux
python scripts/m20_probe.py .runtime/m20/proof
wsl -d Ubuntu -- python3 scripts/m20_probe.py .runtime/m20/proof
```

### 原生繪圖玩家

新版 `b3d-island` 建置根目錄會輸出 `b3d-player-backends.txt`。Windows 開啟 `B3D_RENDER`，Linux 開啟 `B3D_PLAYER_VULKAN`。連同後端清單及 `b3d-save-format.txt` 收集發行輸入。Vulkan 要求 `shaders/vs.spv`、`shaders/ps.spv`，D3D12 要求 `shaders/vs.dxil`、`shaders/ps.dxil`。玩家包只取對應的編譯產物，缺任一檔就無法完成計畫。舊建置無後端清單時沿用軟體繪圖。可用 `b3d-player --capabilities` 確認執行檔實際提供的後端。

以 `scripts/m20_refresh.py` 從前版輸入更新時，`--windows`、`--linux` 分別指定兩平台建置根目錄。換用新的無視窗伺服器時需同時給 `--windows-network` 與 `--linux-network`，兩個目錄各含同版伺服器、客戶端和從實際伺服器取得的 `handshake.json`。只更新離線部分時，保留前版的連線組。

使用 `m20_candidate.py` 產生並解壓候選後，以下檢查會比對封裝與解壓檔案摘要，實際執行玩家，錄製完整任務後逐後端播放、擷取含 HUD 的畫面、存檔並重開。任何自動回退都會使明確指定後端的案例失敗。每次指定新的證據目錄，Linux 需可用的圖形工作階段。WSL 共用目錄中的解壓檔若無執行權限，先在 Linux 家目錄按原封裝權限解壓。

```powershell
python scripts/m20_player_route.py .runtime/m20/proof .runtime/m20/proof/route-win
wsl -d Ubuntu -- python3 scripts/m20_player_route.py .runtime/m20/proof .runtime/m20/proof/route-linux
```

第一個命令要求輸出目錄尚不存在，保留工作空間與未簽索引、封裝、驗證和解壓結果。加上 `--products sdk --channels` 可縮小到 SDK 並測試本機預覽通道並發切換、回退、舊代次、重送、封裝損毀與穩定版拒絕。後兩個命令在解壓的含中文及空格目錄逐檔核對後啟動產品，保留實際命令、輸出及結束碼於 evidence。僅用於自己剛建置的可信候選。這些檢查無法證明乾淨電腦、圖形後端或跨機連線已驗收。

## CLI

`game.release.plan` 的 targets 指定同一發行組的世界集合。未編譯資產時僅支援內建 coast，其他世界採用同一分支 `game.asset.compile` 以 release 模式發布的世界。多世界必填 entry_world_id。例示參數如下。

```json
{"products":["sdk"],"platforms":["windows-x64"],"build_dirs":{"windows-x64":".runtime/m20/pkg/windows"}}
```

- `build_dirs` 可填各平台的絕對路徑或相對工作空間的路徑。未填預設使用原始碼根的 .runtime/game/build 及 .runtime/game/linux。計畫將缺件列於 missing，未知的尖峰記憶體為 null。可給 validation_id 鎖定同分支 M19 驗證紀錄，該紀錄不會變成簽核。
- 以 `plan_id` 呼叫 `game.release.build`。建置前後核對輸入，過期時重新規劃。未完成的封裝保存在 partial 目錄。每包 source、工具來源和清單見[封裝](M20_ARCHIVE.md)。M8 已發布的圖形內容只會送入 player 和 editor。[新建置的玩家](M20_PLAYER_ENTRY.md)預設載入入口場景，以 `--list-worlds` 列出包內場景，`--world <ID>` 選擇場景。Headland 與更早的版本須以 `--content` 顯式載入編譯好的 JSON。這一步未完成通用跨世界轉換，亦不會把顯示資料當作伺服器判定。
- 以 `release_id` 呼叫 [`game.release.verify`](M20_VERIFY.md) 和 [`game.release.inspect`](M20_INSPECT.md)。預覽驗證只核對已選包，八格矩陣仍逐項標示缺包或未有實機證據。重驗失敗的報告使舊通過紀錄失效。網路、存檔或重播相容表的 null 表示尚未證實，不能推定相容。
- `game.release.promote` 和 `game.release.rollback` 支援本機 `preview`。另設的 `stable` 每次都需要管理端綁定、完整實機重驗及[三方簽核](M20_STABLE.md)。初次 expected_generation 為 0，expected_release_id 為 null。後續以同世界集合該通道最新事件的 generation 和 release_id 作比較，回退也遞增代次。使用不同冪等鍵區分每個新寫入請求。發行指標只影響新選擇，並不遷移現存檔案或連線。

詳見[安裝與復原](M20_INSTALL.md)、[跨格式存檔](M20_SAVE.md)、[程序依賴追蹤](M20_TRACE.md)、[SDK 驗證](M20_SDK.md)和[驗收條件](M20.md)。
