# Seawall 編輯器路燈重播

本機候選 [Seawall](M20_SEAWALL_BUILD.md) 的 M20-A04 補充驗收。沿用[原封編輯器路燈量測](M20_EDITOR_LAMP.md)，從本版的 Tk 編輯、兩次編譯與試玩、獨立 CLI 重讀重新取樣。每個後端分別使用兩版輸入及其各自光強歸零的對照。取樣區為地面 2,400 像素，列出有光減去無光的八位元 RGB 通道平均差。

| 平台與後端 | 實際裝置 | 暖光 RGB 平均差 | 冷光 RGB 平均差 | 與 Harborlight 相同的 BMP |
|---|---|---|---|---|
| windows-x64 d3d12 | NVIDIA GeForce RTX 4060 | 40.7425、23.7521、4.7154 | 16.5521、62.4979、85.8017 | 4/4 |
| windows-x64 vulkan | NVIDIA GeForce RTX 4060 | 40.7425、23.7521、4.7154 | 16.5521、62.4979、85.8017 | 4/4 |
| linux-x64 vulkan | llvmpipe (LLVM 21.1.8, 256 bits) | 40.7425、23.7712、4.7592 | 16.5671、62.4983、85.8046 | 4/4 |

[完整報告](M20_SEAWALL_EDITOR_LAMP.json)含兩平台的封裝、建置、來源版本、編譯清單、CLI 證據及每張圖的摘要。Windows 編輯版本由 8a32af2a 變為 0d797f12，Linux 由 8f28eaa9 變為 7732e392。正下方直接照度均由 17.751479 lx 升至 47.337278 lx。每次執行都由原封 editor 包另取試玩程式，兩端的程式摘要均與[前版](M20_HARBORLIGHT_EDITOR_LAMP.json)不同。

Windows 兩條路線均為 RTX 4060。WSL2 使用 Vulkan 軟體裝置。這些畫面僅驗證編輯後的試玩渲染，未驗證 Tk 介面本身用 GPU 繪製、獨立 Linux 硬體、全場景光學精度或乾淨機器。

## 取樣失敗及重測

Linux 首輪要求一幀，但部分畫面在渲染之前已推進兩個模擬步。核對器拒絕這輪。初始成果保留在 `.runtime/m20/seawall/lamp-gpu`，以下是被拒的 Linux 原始記錄。

| 輸入 | 擷取步 | 原始輸出 SHA-256 |
|---|---:|---|
| before | 2 | 3375f0384c34e4f33939f79ff4af95cba84c7e5af97a9d2e1e211a370ea50d60 |
| before-off | 1 | 3fdb07764699d46913850cc7e2d3ad71cc3178558b928f5cf76f3ef9ea380dcd |
| after | 1 | 3e2021d1a5dceb693960e634d560fdb6d8f69e3bf58f5b9cedf62ce44e21e486 |
| after-off | 2 | 97e8a32e39bfc44256228892fda1d02045dd28a32c3c6d68fa0a03074b1efbeb |

Linux 另以相同四份輸入各重測一次，試玩程式參數在 `--frames 1` 外另加 `--ticks 1 --capture-tick 1`。視窗模式的 `--ticks` 不限制步數，`--capture-tick` 設定的是最早可擷取的步數。[視窗迴圈](../../game/play/sdl.cpp)依牆鐘推進，不能由這兩個參數推斷一定取到第一步。實際由核對器逐張確認輸出步、擷取步和擷取幀均為 1。Windows 沿用首輪已通過的八張畫面與原始記錄，兩輪的試驗分開保存。

## 只讀核對

索引 SHA-256 為 `d702db2bdd1f473465dfa40c87e0f652d4307464e62eaf9384811cba8fca5923`。在保有完整 QA 執行紀錄的工作樹執行下列命令，重新核對兩端原包、Tk、CLI、裝置及像素。若要重跑整套測試，依[測量步驟](M20_EDITOR_LAMP.md)另選全新子目錄及本版索引摘要。

~~~powershell
python -B scripts/m20_editor_lamp.py verify .runtime/m20/seawall --output lamp-gpu-fixed --sha256 88e9ad5183ce97a3c4afa093f821833d4953a60e28720a8664b56903bae5ee40
~~~
