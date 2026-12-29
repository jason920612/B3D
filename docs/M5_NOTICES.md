# M5 元件來源與離線查核

本機測試交付包含 B3D 核心及上游執行環境。兩個 ZIP 根目錄都有 `NOTICE.md` 與 `notices/components.json`。開啟這兩份文件即可查詢版本、授權原文的位置、封存檔來源及摘要，無需網路連線。B3D 自有程式碼的發行條件由專案所有者另行決定。

| 套件 | 內容 | 離線資料 |
|---|---|---|
| core、full | [CPython 3.11.9 Windows x64 嵌入版](https://www.python.org/downloads/release/python-3119/) | 原始 `.runtime/python/LICENSE.txt`。模組搜尋與隔離設定由 B3D 提供，包含 python311._pth、pyvenv.cfg 與 b3d_boot.zip。引擎另附的 Python 依引擎授權總覽查核 |
| full | [Blender 4.5.18 LTS 官方執行檔](https://download.blender.org/release/Blender4.5/) | `.runtime/blender/copyright.txt` 和 `.runtime/blender/license/`，保留總覽、第三方授權及 SPDX 原文 |
| full | [Blender 官方原始碼](https://download.blender.org/source/blender-4.5.18.tar.xz)，修訂 `4b433dc91dcc` | `notices/sources/blender-4.5.18.tar.xz`，與 M4 原始基準相同。未修改此來源封存檔，未附自訂候選或工程目錄 |

精簡包的外接引擎由使用者指定。工作空間若使用其他版本或自訂引擎，請核對該引擎實際附帶的授權，不要將完整版的來源清單直接套用至其他建置。

## 打包時檢查

封裝腳本在逐檔清單生成前執行 `scripts/notices.py`。輸入版本鎖在開發樹的 `packaging/notices/upstreams.json`。腳本比對嵌入式 Python、執行階段 DLL、授權原文與指定版本。完整版另核對 Blender 執行檔、27 份版權與授權資料，並在複製原始碼前後比對 SHA-256。少檔、內容不同或將引擎混入精簡包都會阻止這一步通過。請勿在打包時直接覆寫版本鎖來跳過檢查。

使用 PowerShell 在已解壓的完整版根目錄比對來源摘要。

```powershell
$blender = (Get-Content notices/components.json -Raw -Encoding utf8 | ConvertFrom-Json).components.blender
if ((Get-FileHash $blender.source_file -Algorithm SHA256).Hash -ne $blender.source_sha256) {
    throw 'Blender 來源摘要與出貨清單不一致'
}
```

## 對外發行前仍需確認的範圍

本地驗收確認了檔案版本與內容。未對任何外部服務發佈，未為使用者的程式指定新授權。上游封存檔僅含 Blender 官方來源，不能據此認定所有相依庫、安裝材料及自訂修改的來源都已包含。若日後有公開發行計畫，應依實際發行的元件及方式逐項核對上游文件，包含 [Python 授權與異動記錄](https://docs.python.org/3.11/license.html)、Blender 交付檔內的 `license/license.md`、`license/spdx/GPL-3.0-or-later.txt` 第 6 節及各第三方套件原文。確認需一同提供的相依原始碼、建置腳本、發行身分及自有程式條件。這份清單僅供工程盤點。
