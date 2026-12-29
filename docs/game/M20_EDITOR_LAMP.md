# M20-A04　用編輯器包內的試玩程式量測路燈

[路燈工作流](M18_LAMP.md)用 Tk 修改場景，另啟 CLI 讀回版本及照度。這裡核對相同兩份編譯內容在不同圖形後端的實際畫面。只使用 editor 包內的試玩程式與著色器，不引入 player 包。本項量測限於編輯後的試玩畫面。Tk 屬性面板、編輯視口本身的繪製方式、實體顯示器呈現時序和乾淨機器資格都另計。

## 測量方法

1. 從已核可的發行索引對照兩個 editor 壓縮檔、內部清單、元件摘要、建置和計畫版本。每個平台另在私有暫存目錄解包。完成後逐檔重算，確認未新增或修改產品檔。
2. 核對兩次編譯和啟動、規劃和提交共六次 Tk 操作，以及屬性讀回、另一 CLI 的場景版本與實例實體。第一盞燈位於 (-10, 29, 2.6) 公尺，光強 120 cd。修改後位於 (-10, 35, 2.6) 公尺，光強 320 cd。正下方直接照度按光強除以高度平方，由 17.751479 lx 增至 47.337278 lx。兩版的內容摘要和原本試玩的輸入逐一比對。
3. 每條路線啟動四次。兩次保持原始輸入，另兩次只把對應版本的光強設為零，燈罩顏色、位置及場景沿用各自版本。固定第一步與第一幀，檢查光源、裝置、驅動、後端、輸入及圖像摘要。後端回退直接拒絕，Vulkan 須至少 1.3。虛擬、不可辨識及軟體裝置不計入實體圖形路線。
4. 按[遊戲路燈測量](../../scripts/check_m10_lamp.py)的固定視角，在 960 × 540 的 BMP 分別取 x = 680–759 或 200–279，y = 455–484。每個區域共 2,400 個地面像素，避開燈具與介面。下表列開燈減去同版關燈的 RGB 平均差，單位為八位元色階。暖光的紅色差須大於 2 且高於藍色差，冷光的藍色差須大於 2 且高於紅色差。這些色階差僅用來驗證畫面反應，不能換算成照度。

## Harborlight 6206af89

[本版試玩證據](M20_HARBORLIGHT_EDITOR_LAMP.json)取自 [Harborlight 編輯器](M20_HARBORLIGHT_BUILD.md) 的兩份原封包。這兩個試玩程式的 SHA-256 均與前版不同。Windows 的兩條路線使用 RTX 4060，WSL2 Ubuntu 使用 llvmpipe。兩端重新執行 Tk 編輯，分別得到新的來源版本與編譯摘要。在每個平台逐一比對同後端、同場景及同光強，十二張 BMP 與前版相對應的檔案逐位元相同。前版下表所列的六組 RGB 平均差也與本版全部一致。

本機索引 SHA-256 為 `36a61ec369079b4786113e540f32a492d065f0f6548586fc347126d1424e1c9d`。保留原始畫面及 CLI 和 Tk 操作記錄的目錄可用下列指令重新核對。

```powershell
python -B scripts/m20_editor_lamp.py verify .runtime/m20/harborlight --sha256 1b162bf09835ca3ee61a4e345265063d5e34c3861a5519fb02a9574b753e81eb
```

## Foundry 72725643

[兩平台量測摘要](M20_FOUNDRY_EDITOR_LAMP.json)包含封裝摘要、編輯版本、遊戲實例、兩次照度及十二份擷取的指紋。依[發行矩陣](M20_READINESS.md)計算實機支援時，這三條編輯器試玩路線只有兩條使用硬體。

| 平台與路線 | 實際裝置 | 暖光 RGB 平均差 | 冷光 RGB 平均差 |
|---|---|---|---|
| Windows D3D12 | RTX 4060 | 40.743、23.752、4.715 | 16.552、62.498、85.802 |
| Windows Vulkan 1.4.341 | RTX 4060 | 40.743、23.752、4.715 | 16.552、62.498、85.802 |
| WSL2 Ubuntu Vulkan 1.4.335 | llvmpipe | 40.743、23.771、4.759 | 16.567、62.498、85.805 |

在私人副本中，變更單一畫面的一個位元、加入後端回退、重複兩版的編譯識別及把軟體圖形改標硬體均遭拒絕。最後一項即使重算報告摘要也會被原始裝置證據擋下。還原後原始報告核對通過。

## 在本機重現

使用受信任的 Python 3.11 以上。候選目錄需有 [QA](M20_QA.md) 的 `packages`、`lamp-win` 與 `lamp-linux`，保留 Tk 和 CLI 的完整紀錄、原場景 JSON 和試玩輸出。只帶本文附的摘要不能代替實測。在 Windows 倉庫根目錄執行下列指令，WSL 需要顯示服務。每輪使用新的 `--output` 名稱，指定在同一個候選目錄下的子目錄。兩個平台分開擷取，不覆寫前輪。

```powershell
$root = '.runtime/m20/foundry'
$pin = '80d31d39d0e3b73cb498560ed63bce84744a02a796cbb1399689d987cb07ae4b'
$tool = 'scripts/m20_editor_lamp.py'
$run = 'lamp-gpu-repeat'
python -B $tool capture $root --sha256 $pin --output $run
if ($LASTEXITCODE) { throw 'Windows capture' }
wsl -d Ubuntu --exec python3 -B $tool capture $root --sha256 $pin --output $run
if ($LASTEXITCODE) { throw 'Ubuntu capture' }
python -B $tool report $root --sha256 $pin --output $run
```

[驗收程式](../../scripts/m20_editor_lamp.py)的 `verify` 只讀取證據，每次從包與畫面重算結果，不會啟動遊戲。以下命令核對當次保留的 `lamp-gpu` 目錄。對新測量使用對應的 `--output` 與另行核可的報告 SHA-256，因每次執行的實例與時序不同，報告指紋會改變。

```powershell
python -B scripts/m20_editor_lamp.py verify .runtime/m20/foundry --sha256 5fa1c6a43fcb67707f444e14098cc9d553fd1f58f6d2b2ac00d552edbd0ae413
```
