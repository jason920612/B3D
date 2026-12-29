# M20　外部主機的玩家與專服測試

這組工具在測試機上執行一個已核可的產品，建立對應測試批次的原始紀錄。Windows PowerShell 與 Linux Bash 均可離線執行，不需要 Python、Blender、編譯器、額外登入或提升權限。請將玩家和專服分開執行，使用各自的測試委派與輸出目錄。SDK 與編輯器另行驗收。

## 先準備測試材料

- 從測試管理者取得單次 `challenge`、本輪主機代號 `alias`、產品及平台、發行版識別碼和可信索引 SHA-256。挑戰碼為 64 個小寫十六進位字元。代號以小寫英文字母開頭，只含小寫英文字母、數字與連字號，最長 32 字元。請使用隨機代號，不填主機名、帳號、序號或地址。勿自行重用舊挑戰碼。
- 攜帶同一版的 `index.json` 及指定平台的單一原封包，放在同一目錄。玩家用 `player`，專服用 `server`。另帶以下經核可的腳本，置於同一個 `scripts` 目錄。若離線套件未包含外機腳本，請從對應開發版本取得整組腳本，勿混用只支援舊流程的主機工具。
- Windows 使用 [m20_field.ps1](../../scripts/m20_field.ps1)、[m20_machine.ps1](../../scripts/m20_machine.ps1) 和 [m20_host.ps1](../../scripts/m20_host.ps1)。Linux 使用 [m20_field.sh](../../scripts/m20_field.sh)、[m20_machine.sh](../../scripts/m20_machine.sh)、[m20_host.sh](../../scripts/m20_host.sh) 及 [m20_host_json.awk](../../scripts/m20_host_json.awk)，保留 LF 換行。平台相依項目見[主機測試](M20_HOST.md)與[環境量測](M20_MACHINE.md)。
- 使用有足夠空間的私人本機目錄。產品會在原生畫面紀錄中寫入截圖的絕對路徑。輸出路徑的每一層都應避免透露私人資訊，勿使用個人家目錄或共享磁碟。工具拒絕典型使用者目錄。
- 玩家需要可用圖形桌面，Windows 依序測 D3D12 與 Vulkan，Linux 測 Vulkan。專服使用無視窗測試，檢查程序載入的模組。主機裝有顯示卡但未使用，不能直接視作無卡主機。

## 執行

下例假設已取得管理者提供的變數。選用 `-SharedHost` 或 `--shared-host` 表明共用硬體，適用於本機演練。獨立機器可省略此選項。省略只代表尚未確認，腳本不會自行核發實機資格。偵測到 WSL 時仍標記為共用。

Windows PowerShell 5.1 或 PowerShell 7 x64，將 `$private` 指向既有私人目錄。例如在受控的測試磁碟執行下列玩家演練。

```powershell
$newDir = Join-Path $private ('field-' + [guid]::NewGuid().ToString('N'))
.\scripts\m20_field.ps1 -Packages $packages -TrustedIndexSha256 $indexPin `
    -OutputDirectory $newDir -Mode player -Challenge $challenge -Alias $alias -SharedHost
```

Ubuntu x64，從私人暫存目錄執行下列專服演練。暫存磁碟需要允許執行原生檔案和建立硬連結。

```bash
set -eu
private=$(mktemp -d /tmp/b3d-field-XXXXXXXX)
newDir="$private/run"
bash scripts/m20_field.sh "$packages" "$indexPin" "$newDir" server "$challenge" "$alias" --shared-host
```

另一個產品請先取得新的委派，再替換上述 `player` 或 `server`。每次輸出目錄必須尚未存在。執行成功會印出 `run.json` 的 SHA-256。失敗時保留已取得的檔案供診斷，請勿將中途輸出視為通過。

## 核對批次與交接

工具先核對索引，取得第一份主機量測，然後呼叫原生產品。玩家以無視窗模式完成任務、存讀中途進度、重播圖形路線並從圖形存檔重開。每條圖形路線的原生回覆 `renderer.capture.path` 檔名為 `<backend>-<challenge>.bmp`，回覆的圖像摘要須與該 BMP 相符。專服用兩個世界驗證錯版拒絕、連線、步進、隔離與結束，每對原始請求和回覆的 `request_id` 都必須等於 `host-<label>-<challenge>`。

測試結束後再次量測。交接時保留以下檔案的原始位元組與相對位置。

| 交接項目 | 內容 |
|---|---|
| `run.json` | `b3d.field.1`、平台、產品、主機代號、挑戰碼、索引摘要、發行版、UTC 起訖時間與前後量測及主機清單的 SHA-256 |
| `before.json`、`after.json` | 前後環境，分別綁定相同的索引和發行版 |
| `host/evidence/` | 完整原始目錄，保留 `SHA256SUMS`、索引、產品清單、原生回覆、執行紀錄以及玩家或專服的專屬材料 |

不附 `host/` 下的產品壓縮檔、解壓目錄或專服工作區。分享前請先在本機檢查原始輸出，尤其是截圖路徑和系統模組清單。若出現私人資訊，請保留現有檔案在本機，換用匿名目錄和新委派重跑。任何內容修改或換行轉換都會改變摘要。

測試機取得的摘要只供交叉核對。單憑檔案內的代號、挑戰碼、時間或成功欄位無法證明外機身分。管理者仍需獨立核對受信任的主機、委派與完整原件，再依[獨立外機驗收](M20_INDEPENDENT.md)流程簽核。共用開發機演練不會變成獨立硬體的資格。

## Seawall 本機演練

這次使用 Seawall `489a94d4` 的原封玩家與專服，索引摘要為 `d702db2bdd1f473465dfa40c87e0f652d4307464e62eaf9384811cba8fca5923`。兩端的初始環境另見 [Windows 量測](M20_MACHINE_SEAWALL/windows-x64.json) 與 [Ubuntu 量測](M20_MACHINE_SEAWALL/linux-x64.json)。下列四輪各自另有前測、後測，皆為共用機器。這些演練未取得獨立機器簽核。

| 輪次 | 主機清單檔數 | 本機 run.json 的 SHA-256 |
|---|---:|---|
| Windows 玩家 | 33 | `40b622fc9aae39602f0d5abd0fe641e929dbf5771bb623d925b8689d683b5fa2` |
| Linux 玩家 | 25 | `1e81c43e80833ad16576bb1a171c4480cf8dc17b52c548fade06a3e0887c9f57` |
| Windows 專服 | 25 | `27111bd73a910b9d116963b953ee82735a3ef292fb3e8eeb321a01ecdce35036` |
| Linux 專服 | 25 | `14fef7a95fc49df766b04a97866abe5d6a3bf21d668d9e01b7220474d3d3b12a` |

- 四輪在 `.runtime/m20/field-seawall-*/` 保存原件。共 108 個清單成員重新核對一致。逐輪確認開始、前測、後測和結束時間順序正確。
- 玩家三條重播路線都在第 5,207 步返港，領取一次獎勵。三張截圖的檔名和內容摘要都符合原生回覆。Windows 的 RTX 4060 使用 D3D12 及 Vulkan 各繪製 2,490 和 2,537 幀，WSL2 的 llvmpipe 以軟體 Vulkan 繪製 2,947 幀。幀數用來說明重播範圍，沒有用來判定效能。
- 兩端專服各六組請求與回覆均有本輪挑戰碼，雙世界終步分別為 12 和 0。另以舊式主機呼叫驗證兩端仍接受未附挑戰的原有流程。舊流程不作為外機憑據。
- 兩端另在 Harborlight 測試錯誤索引、格式錯誤的挑戰碼與已存在的目的地，三者皆被拒絕，原有報告摘要未變。
