# Windows x64 產品封裝

一般使用者請先讀 [快速開始](M5_START.md) 與 [安裝及回退](M5_INSTALL.md)。此頁供在 B3D **開發原始碼目錄**重建產品的維護者使用。安裝包可獨立執行 CLI，不需要 Python、編譯器或這份開發環境。

## 建置前提

以 64 位元 Windows、CPython 3.11、Visual Studio 2022 C++ x64 工具及 .NET Framework 4.8 建置。請預留兩份展開目錄、下載快取及 ZIP 的磁碟空間。建置時避免有程序使用前一次預演目錄，並保持輸入程式與文件不變。

在開發目錄的 PowerShell 執行以下命令。第一次執行會取得指定版本的官方 Windows 嵌入式 Python、Blender ZIP 與匹配來源。若已備妥下列檔案且通過摘要比對，便不用下載。

| 快取 | 上游與摘要 |
|---|---|
| .runtime/m5/python-3.11.9-embed-amd64.zip | scripts/release_python.py |
| .runtime/m5/blender-4.5.18-windows-x64.zip | packaging/notices/upstreams.json |
| .runtime/m4/blender-4.5.18.tar.xz | packaging/notices/upstreams.json |

```powershell
python -m unittest tests.test_release
python scripts/release.py --preview
python scripts/release.py
```

預演只製作 .runtime/m5/stage/core 和 full，清單標記 preview。安裝器的建置腳本也會準備 dist/setup.exe 與 setup.cmd。正式執行會重建兩份乾淨的目錄並產生下列 ZIP 及同名 .sha256。舊的 stage 會移至 .runtime/m5/old-preview-* 保留，確認不用時可另行管理。需要相同內容的正式目錄而不產生 ZIP 時可用 --stage-only。

- B3D-0.5.0-windows-x64-core.zip 包含 B3D、Python、說明、安裝器及範例，使用本機 Blender。
- B3D-0.5.0-windows-x64-full.zip 另含 Blender 4.5.18 LTS、上游授權及匹配 Blender 原始碼。

## 封裝與核對

腳本一次準備兩版共用的程式和文件，僅複製產品模組、說明、協議資料及指定示範。工作空間、驗收輸出及自編譯候選不在收錄範圍內。完整版從經過 SHA-256 比對的上游壓縮檔重新提取，略過除錯符號與生成快取。兩份封裝各自執行[上游授權資料檢查](M5_NOTICES.md)。

manifest.json 為 UTF-8。files 記錄除清單本身以外所有交付檔案的相對路徑、長度與 SHA-256。壓縮時再比對一遍來源摘要，完成後重開 ZIP 比對清單、目錄與 CRC。相同程式內容、二進位輸入、Python 與壓縮庫會使用固定檔案排序和時間。不同編譯器版本或未支援確定性輸出的安裝器編譯器仍可能改變最終雜湊值。摘要可偵測檔案是否有變，不提供製作者的數位簽章。

```powershell
Get-ChildItem .\dist\*.zip | ForEach-Object {
    $expected = (Get-Content ($_.FullName + '.sha256') -Raw).Split(' ')[0]
    if ((Get-FileHash $_.FullName -Algorithm SHA256).Hash -ne $expected) {
        throw "ZIP digest mismatch for $($_.Name)"
    }
}
.\.runtime\m5\stage\full\b3d.exe doctor --verify --json
```

產品驗收還應從 ZIP 安裝到另一個目錄，逐項依 [發行驗收](M5_VERIFICATION.md) 檢查。開發用主機、編譯環境與已安裝產品的前提請分開記錄。
