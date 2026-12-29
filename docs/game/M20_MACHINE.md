# M20　離線執行環境量測

在實際要安裝產品的磁碟建立私人目錄，放入待測套件與下列量測工具。在[執行主機驗收](M20_HOST.md)前先記錄環境。腳本可在無網路、無 Python、無 Blender 及無管理員權限下使用。它不安裝驅動、不執行封裝內的程式，也不變更任何發行通道。

## 對應發行版

從獨立可信紀錄取得該次發行的索引 SHA-256。例子使用 [Foundry 的八包索引](M20_FOUNDRY_BUILD.md)。在兩個平台共用同一部主機時，應明確標記共用。腳本拒絕覆寫已存在的檔案。兩個參數 `Index` 及 `TrustedIndexSha256` 都省略時只做環境預檢，無法將報告用作特定發行版證據。

### Windows x64

帶上 [m20_machine.ps1](../../scripts/m20_machine.ps1)。使用 Windows PowerShell 5.1 或 PowerShell 7 的 64 位元版本。從離線包解開的根目錄執行下例，或指定其他已存在且可寫的目錄。若量測 SDK，先在原本的開發命令環境中執行。

```powershell
$pin = '80d31d39d0e3b73cb498560ed63bce84744a02a796cbb1399689d987cb07ae4b'
$idx = '.\dist\B3D-M20-preview-72725643\index.json'
.\scripts\m20_machine.ps1 -OutputFile '.\windows-x64.json' -Index $idx -TrustedIndexSha256 $pin -SharedHost
```

工具版本預設來自 Windows 檔案版本資源。找不到工具或沒有版本欄位時記為 `null`。需要查詢沒有版本欄位的 Ninja 時，另指定 `-TrustedNinjaSha256` 及事先確認的原生執行檔摘要。工具會先核對命令環境選中的 Ninja，只在相符時執行 `--version`。僅對受信任的工具及目錄使用此選項。

### Linux x64

帶上 [m20_machine.sh](../../scripts/m20_machine.sh) 及同一目錄的 [m20_host_json.awk](../../scripts/m20_host_json.awk)，兩者保留 LF。使用 Ubuntu、Bash、GNU coreutils、awk、sed、glibc 工具與 /proc。檔案系統須支援硬連結。WSL 建議將輸出放在原生 Linux 目錄。腳本只從系統目錄查找工具，不讀取自訂開發環境中的工具。要測其他版本時，請同時更換路徑和摘要。

```bash
pin=80d31d39d0e3b73cb498560ed63bce84744a02a796cbb1399689d987cb07ae4b
idx=dist/B3D-M20-preview-72725643/index.json
bash scripts/m20_machine.sh "$HOME/linux-x64.json" "$idx" "$pin" --shared-host
```

兩端成功時只印出報告檔的 SHA-256，請在傳送報告前另行記錄。索引只用於比對位元組和讀取發行識別，實際產品仍須按[驗收流程](M20_QA.md)逐檔核對。

## 如何判讀 `b3d.machine.1`

| 欄位 | 來源及界線 |
|---|---|
| `release_id`、`index_sha256`、`measured_at` | 受測版、索引摘要與量測 UTC 時刻。獨立預檢的前兩者為 `null`。 |
| `environment`、`shared_host` | Linux 核心標識含 WSL 或 Microsoft 時回 `wsl` 並設共用。其他環境為 `unknown`。共用欄位只會是 `true` 或 `null`，未標記不證明獨立實機。 |
| `os`、`cpu`、`memory` | 作業系統和核心版本、CPU 型號及邏輯處理器數、可見記憶體。Windows 以 IsProcessorFeaturePresent 查詢常用 SIMD 等指令，Linux 取首個 /proc/cpuinfo 旗標集合。兩者可觀察範圍不同。 |
| `storage` | 報告所在磁碟的檔案系統、總容量及當下可用位元組。Windows 使用磁碟機根目錄，請勿以轉接點或掛入其他磁碟的子目錄推定容量。 |
| `gpu` | Windows 的顯示控制器和驅動，Linux 的 NVIDIA 管理介面或 DRM 卡、可讀寫渲染裝置。NVIDIA 可查詢時以 MiB 換算記憶體，不依賴 32 位元的 AdapterRAM。Vulkan 與 D3D12 只核對系統載入器存在。空清單不證明無顯示卡，WSL 能看到實體裝置也不證明 Vulkan 走該卡。 |
| `libraries`、`tools` | 抽樣系統庫的 SHA-256、檔案或發行套件版本及工具版本。Linux 依 ldconfig 的 x86-64 清單及 dpkg-query，Windows 僅核對系統目錄。實際載入模組另看[程序追蹤](M20_TRACE.md)。 |

不收錄帳號、主機名稱、裝置序號、網路位址、環境變數清單或使用者目錄。硬體型號與軟體版本仍可能區分不同配置，分享前先檢視檔案。兩端都固定 `clean_host_verified=false` 與 `gpu.hardware_backend_verified=false`。本報告只能協助核對環境，不能自行證明乾淨安裝、硬體加速、效能達標或允許發行。

## Foundry 本機實測

Foundry 的索引在 QA 執行後另行綁定。這份事後量測不能回推當時環境。兩端共用 Ryzen 7 5700X3D、RTX 4060 開發機。Windows 11 與 WSL2 Ubuntu 26.04 可見記憶體及儲存空間不同。首次 Windows 量測在編譯環境外執行，沒有 `cl.exe` 和 Ninja 的可讀版本。

| 原始報告 | SHA-256 |
|---|---|
| [Windows PowerShell 5.1](M20_MACHINE_FOUNDRY/windows-x64.json) | `303550c8b4d281173efb67d4ddc2fe0cd47728189f39da4a3c0bbb482dd60a4c` |
| [WSL2 Bash](M20_MACHINE_FOUNDRY/linux-x64.json) | `99ae9d6b03eeb656f451a0e46a424ce8ae595c022d4a229a08e7209c41d23cea` |

另用 PowerShell 7 和 Bash 驗證無索引預檢、繁體中文路徑、拒絕錯誤索引及拒絕覆寫。已在開發命令環境驗證 Ninja 版本查詢及錯誤執行檔摘要拒絕。

## Harborlight 本機量測

兩端於 Harborlight 封裝完成後量測，綁定 `6206af89` 原封索引 SHA-256 `36a61ec369079b4786113e540f32a492d065f0f6548586fc347126d1424e1c9d`。Windows 在開發命令環境中偵測到 MSVC 19.44、CMake 4.3.3 及已核對摘要的 Ninja 1.13.2。Ubuntu 端偵測到 Clang 21.1.8、CMake 4.2.3 和 Ninja 1.13.2。這些是量測時可查到的工具，不代替各產品的實際編譯記錄。

| 原始報告 | SHA-256 |
|---|---|
| [PowerShell 7](M20_MACHINE_HARBORLIGHT/windows-x64.json) | `3e14abbfc10366542e0292715c597e1b7639c8425348a2a8ae1b9cd7eb508880` |
| [WSL2 Bash](M20_MACHINE_HARBORLIGHT/linux-x64.json) | `2936118ee122c46e618f0796d5e1a6ded5724d063cac8f1e35d228c522ebcfca` |

兩份報告的 `shared_host` 均為真，且硬體規格與[指定參考機](VALIDATION.md)不一致。WSL 的 NVIDIA 介面可見實體顯示卡，圖形指令是否實際使用該裝置仍須另查執行報告。
