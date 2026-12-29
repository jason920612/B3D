# M20-A01、A02 發行程序開檔與裝置追蹤

[驗收條件](M20.md) · [其他實測](M20_EVIDENCE.md) · [腳本](../../scripts/m20_runtime_trace.py)

## Inlet 發行程序複驗

候選 `c24046637c2ae33eb7b86cd5ce55851536e23fe595943c786764d65eb330d41e` 的 Windows CDB 21 項與 WSL2 strace 15 項通過，九份原始日誌符合報告記錄的 SHA-256。雙端在第 120 步保存預設 `coast` 任務再重開，第 5,207 步終態與 Estuary 相同。兩個專服實例分別到第 12、0 步，未觀察到受檢媒體裝置。

| 報告 | 專服模組及路徑數 | 120 步回放的模組數、開檔路徑數及幀數 | 報告 SHA-256 |
|---|---|---|---|
| Windows CDB | 15、23 | RTX 4060 D3D12 為 70、111、56，Vulkan 為 73、211、32 | `50e518bbb6fb089ef6167521664eeb83a9c1307ee2342d8614fdf9eccb645dc7` |
| WSL2 strace | 7、17 | llvmpipe Vulkan 為 73、172、20 | `b8b2ca3ebc8dd3af9fbe3be02fb06adb2491c0b5396a5d2da65ab6128e63e3fb` |

報告位於 `.runtime/m20/inlet/trace-{windows,linux}/report.json`。本次限同一部開發機的預設世界及專服，未評定效能或 Linux 實體 GPU。

## Estuary 發行程序複驗

候選 `870b9c658df7ab636f1197eabf47f5701270bc79638a3dadf56866ff0ecc4a75` 的 Windows CDB 21 項與 WSL2 strace 15 項通過，九份日誌符合其 SHA-256。兩端皆以預設 `coast` 在第 120 步儲存後重開，第 5,207 步終態與 Causeway 相同。兩個專服實例分別到第 12、0 步，未觀察到受檢媒體裝置。

| 報告 | 專服模組及路徑數 | 120 步回放的模組數、開檔路徑數及幀數 | 報告 SHA-256 |
|---|---|---|---|
| Windows CDB | 15、23 | RTX 4060 D3D12 為 70、111、53，Vulkan 為 73、211、41 | `3abc85aeafe41a901399510d9cf9008611038ff5a3f58009b1bc92d00cf403fa` |
| WSL2 strace | 7、17 | llvmpipe Vulkan 為 73、212、21 | `9eea5c75b3409c3c7c6e8ebbfd92c1e84b9c1900ad9a2d9772b7af6bfddff448` |

報告位於 `.runtime/m20/estuary/trace-{windows,linux}/report.json`。這組追蹤只涵蓋預設世界及專服，未評定效能、獨立乾淨機或 Linux 硬體 GPU。

## Causeway 發行程序複驗

候選 `b9b07bbf5993c8562b40c2c5a974555465e613c74bce363b15516a448e8e4df1` 的 Windows CDB 21 項與 WSL2 strace 15 項均通過，九份日誌摘要均與報告相符。兩端皆以三世界包的預設 `coast` 開始，在第 120 步保存後重開。第 5,207 步的終態摘要與單世界前版 Headland 相同。專服實例分別到第 12、0 步，未觀察到受檢媒體裝置。

| 報告 | 專服模組及路徑數 | 120 步回放的模組數、開檔路徑數及幀數 | 報告 SHA-256 |
|---|---|---|---|
| Windows CDB | 15、23 | RTX 4060 D3D12 為 70、109、53，Vulkan 為 73、211、34 | `10f8dd824a8b9d0cddcb4fe9f872adc84a2248c01fb0cf8a26179272dfa5438a` |
| WSL2 strace | 7、17 | llvmpipe Vulkan 為 73、165、21 | `38ab5695e6ee436eca14ddd780e881166ab98cd00bbdbe215083508f34cc645b` |

報告位於 `.runtime/m20/causeway/trace-{windows,linux}/report.json`。此處只核對預設世界的開檔行為，未據此評定另兩個世界、效能或 Linux 硬體圖形支援。

## Headland 發行程序複驗

候選 `9a53572771c1e8e9768a794152fed574702f5ee969bc853613c409c80dc4c660` 的 Windows CDB 21 項和 WSL2 strace 15 項均通過。九份日誌的 SHA-256 均符合報告。兩端都從第 120 步重開並於第 5,207 步完成，終態摘要與 Seawall 相同。專服各有兩個實例，分別到第 12、0 步，未觀察到受檢媒體裝置。

| 報告 | 專服模組及路徑數 | 120 步回放的模組數、開檔路徑數及幀數 | 報告 SHA-256 |
|---|---|---|---|
| Windows CDB | 15、23 | RTX 4060 D3D12 為 70、111、27，Vulkan 為 73、207、26 | `b7c30f96ac129c420e6c2a7a99cd0dd0722799a64b9d27e198bff870ea7c37bc` |
| WSL2 strace | 7、17 | llvmpipe Vulkan 為 73、165、21 | `507e2d1b63cbbc1b500c3308cf457a16ba40c50f1f6749a5bcb93f4d1b522c89` |

報告位於 `.runtime/m20/headland/trace-{windows,linux}/report.json`。本次在同一部開發機上追蹤，未據此評定效能或 Linux 硬體圖形支援。

## Seawall 發行程序複驗

候選 `489a94d4f68161b2955fe2981eb862c316a78bfcdcd47730e653d7ea18f128c5` 的 Windows CDB 21 項與 WSL2 strace 15 項均通過，九份日誌與報告摘要相符。雙端各從第 120 步重開並在第 5,207 步完成，終態摘要與 Harborlight 相同。兩個專服實例分別到第 12、0 步，未觀察到受檢媒體裝置。

| 報告 | 專服模組及路徑數 | 120 步回放的模組數、開檔路徑數及幀數 | 報告 SHA-256 |
|---|---|---|---|
| Windows CDB | 15、23 | RTX 4060 D3D12 為 70、111、50，Vulkan 為 73、207、33 | `1a28f1f15ec7963a7e4e790f8d76a0120aae162822512d22ec70213aaa87dce5` |
| WSL2 strace | 7、17 | llvmpipe Vulkan 為 73、244、21 | `539806e15da7867130b660ddf1feca294a65bb5f0801fc8466f5593d0f56e01f` |

報告位於 `.runtime/m20/seawall/trace-{windows,linux}/report.json`。只在同一部開發機追蹤，未據此評定效能或 Linux 硬體圖形支援。

## Harborlight 發行程序複驗

候選 `6206af897bf7758bf2f1b6be723a57b9d811b0f23f84f7a068117a7c3355bb6a` 兩平台共 36 項通過，並比對九份日誌摘要。從第 120 步接續的玩家皆於第 5,207 步返港，終態與 Foundry 相同。專服兩世界分別為 12、0 步，無受檢媒體裝置開檔。

| 報告 | 專服模組及路徑數 | 120 步回放的模組數、開檔路徑數及幀數 | 報告 SHA-256 |
|---|---|---|---|
| Windows CDB | 15、23 | RTX 4060 D3D12 為 70、111、90，Vulkan 為 73、207、63 | `ee3116703d504cc96bc5a80a4a478f7aa60313e942851c2b0c73da50ae7996d4` |
| WSL2 strace | 7、17 | llvmpipe Vulkan 為 73、164、23 | `e3ef27c28cea6ecbdec477bd46faf6dd7400905fa8aa717d1c9fde40facedad2` |

報告位於 `.runtime/m20/harborlight/trace-{windows,linux}/report.json`。測試限同機 Windows 與 WSL2。列出的幀數只表示實際繪圖，不用於評定效能。

## Foundry 發行程序複驗

候選 `72725643fe86b3b4bcca822a2f14e34e1a96be3156ac26e3273318cfdae332fc` 在同機 Windows CDB 與 WSL2 strace 分別通過 21、15 項檢查。九份原始日誌摘要全部符合報告。兩端無視窗玩家都從第 120 步重開，於第 5,207 步返港，終態為 `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5`。

| 程序 | 模組數 | 開檔路徑數 | 追蹤時觀察 |
|---|---:|---:|---|
| Windows D3D12 | 70 | 111 | RTX 4060，38 幀 |
| Windows Vulkan | 73 | 207 | RTX 4060，37 幀 |
| WSL2 Vulkan | 73 | 165 | llvmpipe，21 幀 |
| Windows 專服 | 15 | 23 | 兩世界各到第 12、0 步，未見受檢媒體裝置 |
| WSL2 專服 | 7 | 17 | 兩世界各到第 12、0 步，沒有 /dev 開檔 |

三個圖形後端均成功重播 120 步。上表只計追蹤時的繪圖活動，不代表幀率或效能合格。WSL2 使用軟體 Vulkan，未測 Linux 實體 GPU。

| `.runtime/m20/foundry/` 下的報告 | SHA-256 |
|---|---|
| `trace-windows/report.json` | `fbfa3af76e9462f5db589445a65fa80a70011590409003ee90bc97a68e8ee5f8` |
| `trace-linux/report.json` | `4ca847b4e15a5b595b0ea095e7dfea6994ec93af15cca5d9e06c75940e37ff7f` |

## Breakwater 發行程序複驗

候選 `0816f1cf73d906201f0101b6bfb90083d90dbf819adab253546630b16a751147` 使用[雙平台交付驗收工具](M20_QA.md)的 `trace` 階段。Windows CDB 21 項和 WSL2 strace 15 項全部通過。九份原始日誌的 SHA-256 另行比對，均符合各自的報告。

| 程序 | 模組數 | 開檔路徑數 | 實測結果 |
|---|---:|---:|---|
| Windows D3D12 | 71 | 110 | RTX 4060，114 幀 |
| Windows Vulkan | 74 | 208 | RTX 4060，85 幀 |
| WSL2 Vulkan | 73 | 171 | llvmpipe，27 幀 |
| Windows 專服 | 15 | 23 | 兩個世界各到第 12、0 步，未開啟受檢媒體裝置 |
| WSL2 專服 | 7 | 17 | 兩個世界各到第 12、0 步，未開啟 /dev 裝置 |

三條圖形路線重播 120 步，均使用指定後端。無視窗玩家分別從第 120 步重開，於第 5,207 步完成，兩端終態均為 `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5`。上述幀數只記錄載入追蹤期間的繪圖活動，不評定效能。兩端共用硬體，尚未驗證乾淨機器與 Linux 實體 GPU。

| `.runtime/m20/breakwater/` 下的報告 | SHA-256 |
|---|---|
| `trace-windows/report.json` | `a6473168af4b9a414347e382a97848fc3060e5ed5c8c7b67967d21f76d4860cc` |
| `trace-linux/report.json` | `4bb6894c82512f6a7fc3c629047415a2d91fda0d12da0964650e29f70b5029de` |

## tide 發行程序複驗

候選 `d3ff537ef259cd61ecab6623c287fc572545f8e863afe1ee6f9af5b98e4e5094` 在 Windows 與同機 WSL2 各由解壓產品啟動。Windows CDB 的 21 項和 WSL2 strace 的 15 項檢查全部通過。另核對了兩份報告所列的九份原始日誌摘要。

| 程序 | 模組數 | 開檔路徑數 | 實測結果 |
|---|---:|---:|---|
| Windows D3D12 | 70 | 109 | RTX 4060，66 幀 |
| Windows Vulkan | 73 | 207 | RTX 4060，37 幀 |
| WSL2 Vulkan | 73 | 226 | llvmpipe，21 幀 |
| Windows 專服 | 15 | 23 | 兩個世界各到第 12、0 步，未開啟受檢媒體裝置 |
| WSL2 專服 | 7 | 17 | 兩個世界各到第 12、0 步，未開啟 /dev 裝置 |

各視窗重播 120 步，預設日光陰影關閉。兩端另由無視窗玩家讀回第 120 步存檔，在第 5,207 步完成任務，終態摘要均為 `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5`。上述繪圖幀數是在追蹤程序時取得，不能作為效能量測。尚待乾淨系統及 Linux 實體 GPU 驗收。

| `.runtime/m20/tide/` 下的報告 | SHA-256 |
|---|---|
| `trace-windows/report.json` | `3a49208258fc4fd5c70e21da3b6e0740001277ce1d377bf8bf15081910139800` |
| `trace-linux/report.json` | `406d5ca087af28e183577aad6365edfa4aecd270c42ebd06ce80eb29210d9a98` |

## beacon 發行程序複驗

本機 `.runtime/m20/beacon` 的 `release_id` 為 `17b4d51a1b7a5f2178ea390d7e80e369f1bf8f33bd3a8f33aae17f1ca42219b3`。直接使用這批解壓包。Windows CDB 21 項、WSL2 strace 15 項檢查通過，逐一核對九份原始日誌與報告的 SHA-256，均一致。

| 路線 | 模組／開檔路徑數 | 實際觀察 |
| --- | ---: | --- |
| Windows D3D12 | 70／111 | RTX 4060，D3D12CreateDevice、ShowWindow，繪製 63 幀 |
| Windows Vulkan | 73／207 | RTX 4060，vkCreateDevice、ShowWindow，繪製 32 幀 |
| WSL2 Vulkan | 73／204 | llvmpipe 軟體渲染，繪製 20 幀，未驗證 Linux 實體 GPU |
| Windows 伺服器 | 15／23 | Afd、CNG、KsecDD、SrpDevice，兩世界為 12、0 步 |
| WSL2 伺服器 | 7／17 | 無 /dev 開檔，兩世界為 12、0 步 |

各視窗重播 120 步，著色器路徑、檔案摘要、首幀 BMP 和玩家回報相符，無後端切換。兩平台從第 120 步存檔另起無視窗程序，在第 5,207 步通關。兩個檢查點摘要與 graphics 節相同。Windows 首幀位於 tick 1，兩後端的 BMP 完全一致。WSL2 首幀位於 tick 6。無視窗玩家仍載入 Windows 的 `d3d12.dll` 或 Linux 的 `libvulkan.so.1.4.341`。兩端伺服器均未觀察到受檢的視窗、圖形或音訊依賴。

| beacon 目錄內的報告 | SHA-256 |
| --- | --- |
| trace-windows/report.json | `ef3e4ae776854cfd3fea2da795898df5b74d7b508559264660e7a6775fe91045` |
| trace-linux/report.json | `96bbd204fecbf2c621e1dbb4f04e3bc756dd0be82b46fc36b14661fa20a54581` |

## walk 候選逐後端複驗

本機 `.runtime/m20/walk` 的 `release_id` 為 `e02a30329e931b999d2fce53f62541a69153c4e736d8bd0b453cf201a3bd8f1e`。在下述同一組 Windows、WSL2 環境直接啟動解壓後的玩家和伺服器。Windows 21 項、Linux 15 項檢查通過。三條圖形路線各自重播相同的前 120 步，實際後端符合指定值，沒有切換後端。每次都核對包內頂點與像素著色器的 manifest 摘要、開檔路徑及首幀 BMP 摘要。

| 程序 | 模組／開檔路徑數 | 實際觀察 |
| --- | ---: | --- |
| Windows D3D12 | 70／109 | RTX 4060，D3D12CreateDevice、ShowWindow、vs.dxil、ps.dxil，繪製 64 幀 |
| Windows Vulkan | 74／208 | RTX 4060，vkCreateDevice、ShowWindow、vs.spv、ps.spv，繪製 49 幀 |
| WSL2 Vulkan | 73／165 | Mesa llvmpipe 26.0.8，Vulkan 1.4.335，X11、vs.spv、ps.spv，繪製 21 幀。由 CPU 執行 |
| Windows 伺服器 | 15／23 | 裝置路徑只有 Afd、CNG、KsecDD、SrpDevice |
| WSL2 伺服器 | 7／17 | 未記錄到 /dev 開檔或顯示、音效服務連線 |

兩平台從 120 步存檔續玩到 5,207 步，兩個檢查點摘要與下節相同。兩端無視窗玩家仍分別載入 `d3d12.dll` 和 `libvulkan.so.1.4.341`，Windows Vulkan 也載入 `d3d12.dll`。因此需分別核對模組載入與裝置建立。兩個伺服器均未觀察到這些模組，雙世界的 tick 分別為 12 和 0。

兩條 Windows 路線的 960×540 首幀均在 tick 1，BMP SHA-256 同為 `dd3787b962bc8d8f44cbee6ae10a1e9c21b4d90af86a8a8af7137cd540dff776`。Linux 首幀在 tick 6，不作同時點像素比較。繪製幀數受追蹤環境影響，不作效能基準。各報告同目錄保留後端同名的 `.log` 與 `.bmp`。

| walk 目錄內的報告 | SHA-256 |
| --- | --- |
| trace-windows/report.json | `17a6e286a45c0b780a0a13465aed08ddd191a7989a85b63444bfde8fc1d78268` |
| trace-linux/report.json | `a55184367b5500a07848c710d90000a3152966fdd4963371a4460e5eca58d50e` |

## 逐後端重跑

每個 `--backend` 各啟動一個視窗程序。以下以 beacon 為例，重跑其他版本時替換候選路徑，使用新目錄以保留舊證據。

```powershell
python scripts/m20_runtime_trace.py .runtime/m20/beacon --output .runtime/m20/beacon/trace-new-win --tool .runtime/m20/trace-tools/amd64/cdb.exe --backend d3d12 --backend vulkan
```

```sh
LD_LIBRARY_PATH="$PWD/.runtime/m20/trace-tools/usr/lib/x86_64-linux-gnu" python3 scripts/m20_runtime_trace.py .runtime/m20/beacon --output .runtime/m20/beacon/trace-new-linux --tool .runtime/m20/trace-tools/usr/bin/strace --backend vulkan
```

## graphics 舊候選

本機 `.runtime/m20/graphics` 的 `release_id` 為 `4611d0e336930b4f90e378c631473a2092c90449b739132a3ee23902a38c8868`。僅涵蓋這批解壓檔。Windows 版本 10.0.26200 搭配 x64 CDB 10.0.29708.1000，Linux 為 WSL2 核心 6.18.33.1、glibc 2.43 搭配 strace 6.19。

| 階段 | Windows 映像／開檔路徑數 | Linux 可執行映射／開檔路徑數 | 核對結果 |
| --- | ---: | ---: | --- |
| save | 22／18 | 46／52 | 120 步預算耗盡，依預期回傳 1，產生存檔及輸入紀錄 |
| resume | 21／9 | 46／49 | 另起玩家開啟 progress.json，第 5,207 步完成 |
| window | 34／31 | 47／86 | 開啟 session.json，視窗重播 120 步，兩平台均與存檔時摘要一致 |
| server | 15／23 | 7／17 | 開啟 authority.lock，island 前進到 12，control 維持 0，正常停止 |

兩平台第 120 步摘要為 `aab69f4631c2a9f7adf90b64202a5fbad51922c88f5c466aa73a8d198d1e3a23`，續玩終點為 `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5`。各次均未觀察到 Python 或 Blender 模組。

- Windows 玩家記錄到 `CreateWindowExW` 和 `ShowWindow`（非零 HWND，顯示參數 5）。重播未觀察到 waveOutOpen、D3D12CreateDevice 或 vkCreateDevice。這批玩家沒有後端選項。
- Linux 玩家先連線到抽象 X11 位址失敗，再成功連線到 X11 檔案系統 socket 和 WSLg PulseServer。這能證實顯示、音訊服務連線，未獨立驗證音訊輸出或實體 GPU。
- Windows 伺服器觀察到 Afd、CNG、KsecDD、SrpDevice。Linux 伺服器未觀察到 /dev 開檔或 connect 呼叫。兩邊均未命中腳本檢查的視窗、圖形或音訊模組與裝置。Windows 測試機有 GPU，Linux 測試只移除伺服器的顯示和音訊相關環境變數。仍需無 GPU 服務主機。

本機報告位於候選目錄，路徑和 SHA-256 如下。

| 報告 | SHA-256 |
| --- | --- |
| trace-windows/report.json | `bfd01ea32dd883ba1a7d4f1a416dfbdcacd2bafa93e214ce23a79feb9603c568` |
| trace-linux/report.json | `50ab45bdb7354a7db4e28f072c065c3ce2d5f41b87548b73cfe399ae0fc69dbc` |

## 重跑

使用可信任的本機候選和新的輸出目錄。Windows 需 x64 CDB 及配套 DLL，Linux 需 strace。指定 `--window` 時需要桌面環境，會短暫開啟島嶼視窗。省略可單獨驗證無視窗流程。工具位於 PATH 時可省略 `--tool`。

```powershell
python scripts/m20_runtime_trace.py .runtime/m20/graphics --output .runtime/m20/trace-new-win --tool .runtime/m20/trace-tools/amd64/cdb.exe --window
```

```sh
python3 scripts/m20_runtime_trace.py .runtime/m20/graphics --output .runtime/m20/trace-new-linux --window
```

本機 WSL 若沿用解壓的工具，可在專案根目錄執行下列指令。strace 啟動受測程序時移除工具專用的 LD_LIBRARY_PATH。

```sh
LD_LIBRARY_PATH="$PWD/.runtime/m20/trace-tools/usr/lib/x86_64-linux-gnu" python3 scripts/m20_runtime_trace.py .runtime/m20/graphics --tool .runtime/m20/trace-tools/usr/bin/strace --output .runtime/m20/trace-new-linux --window
```

腳本核對索引所列 manifest 與執行檔雜湊，只啟動此次候選的玩家與伺服器。控制命令透過臨時根目錄和 loopback 送入，追蹤範圍為常駐伺服器，未追蹤控制命令的短命程序。輸出包含各階段原始日誌、指令、日誌摘要、模組和開檔清單、檢查結果、存檔及重播輸入。日誌含主機路徑，對外分享前需檢查。

## 證據界線

- CDB 的 ModLoad 包含主程式和初始相依映像。從初始中斷點開始記錄 NtCreateFile、NtOpenFile 的名稱參數，包含嘗試及失敗，可能是相對名稱。啟動前段的載入器開檔不在範圍內。裝置 API 紀錄為進入呼叫，須搭配後續事件和玩家回傳判讀。
- strace 的原始紀錄涵蓋檔案系統呼叫、mmap、connect 和執行緒。摘要只計有回傳路徑的成功開檔與具 PROT_EXEC 的檔案映射，不含核心直接載入的主程式。兩平台各欄均依字串去重，不能直接對比數量。
- 此檢查不能排除所有未聲明依賴。beacon 與 walk 的逐後端追蹤只到第 120 步，未涵蓋乾淨帳號、全程視窗通關、其他地圖、無 GPU 主機或跨主機連線。因此 A01 和 A02 仍為部分驗證。
