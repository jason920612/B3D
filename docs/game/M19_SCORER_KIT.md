# M19　獨立 NPC 避障研究套件

AI 可以在本機開啟[完整範例](../../examples/scorer/README.md)，讀取基準評分器、提出新的速度評分規則，經核准後編譯一對無視窗原生宿主並比較結果。解開的套件已包含創作 CLI、原生來源與範例，不需 Git 工作樹、Blender、模型服務或 Jetty 編輯器。它只支援這次研究所需的來源集合。這個套件沒有授予任何候選執行權限。

## 取得及核對

本機檔案為 `dist/B3D-M19-scorer-ce53d940.zip`，共 2,699,389 位元組。從可信交付紀錄獨立核對以下 SHA-256，勿以待驗 ZIP 自己算出的值作為信任依據。

| 核對對象 | SHA-256 |
|---|---|
| 完整 ZIP | `ce53d940d49b0552988f3ca0d32808e3a007fdeca62e5636d80f2dc540f74100` |
| `source.json` 所列 235 個輸入的路徑與摘要表 | `8f3e3bc03a0a795fefdd863d679f120c0adcf3c3fd753b7fceef2692c7039f9d` |
| `game.research.source` 對 `npc_clearance` 的基準 `source_digest` | `2d63ca79a65a514788620589d8a392e5c73b008cbfbe105314e04f6879612ff9` |

可自行核對 ZIP 摘要後以系統工具解開到新的私人目錄。若另有可信任的[核對工具](../../scripts/m19_scorer_kit.py)及同目錄的 [M19 來源驗證函式](../../scripts/m19_authoring.py)，以下命令會在寫入前驗證整個 ZIP、內部清單、每筆資料及封裝格式。只想核對時改用 `verify` 並省略 `--destination`。工具不會執行套件內的程式。目的地的上層須已存在，目的地本身不得存在。

Windows PowerShell

```powershell
python -I -B scripts/m19_scorer_kit.py extract --archive dist/B3D-M19-scorer-ce53d940.zip --sha256 ce53d940d49b0552988f3ca0d32808e3a007fdeca62e5636d80f2dc540f74100 --destination "$HOME/scorer"
if ($LASTEXITCODE) { throw 'Kit verification failed' }
Set-Location "$HOME/scorer"
python -I -B examples/scorer/study.py plan ../study-one
```

Linux Bash

```bash
set -e
umask 077
python3 -I -B scripts/m19_scorer_kit.py extract --archive dist/B3D-M19-scorer-ce53d940.zip --sha256 ce53d940d49b0552988f3ca0d32808e3a007fdeca62e5636d80f2dc540f74100 --destination "$HOME/scorer"
cd "$HOME/scorer"
python3 -I -B examples/scorer/study.py plan ../study-one
```

操作需要 Python 3.11 以上。規劃使用套件外的全新工作空間，請先閱讀輸出的差異、影響範圍及來源版本。核對後依套件內 `examples/scorer/README.md` 分別執行建置及驗證。上表摘要均不能代替對候選來源的獨立審閱及授權。編譯需要 CMake 3.25 以上、Ninja 及 C++23 工具鏈。Windows x64 使用 Visual Studio 2022 和 Windows SDK，Linux x64 使用 Clang、glibc 與 OpenSSL 3 開發套件。原生程式繼承本機帳號權限，請只操作自己信任的來源。

## 從 Git 重建

首包 `ecaf2af1` 的 96 份原生輸入通過了清單比對，但在 Windows 及 Linux 實際編譯基準時均失敗。`game/npc/session.cpp` 需要 `game/play/npc_intent.hpp`，它還引用 `game/play/npc_motion.hpp`。新版將兩份標頭一併納入唯讀來源，未啟用整個玩法模組。基準與候選摘要因而改變，舊的計畫與核准摘要不得沿用。

重建端需要取得固定提交及[封裝工具](../../scripts/m19_scorer_kit.py)。98 個原生研究輸入取自 `1e541aaebf3746d8b2b5b1941a7913286ea2cf1c`，包含平台建置腳本、評分介面及登錄規則。133 個 Python 檔及三個範例檔取自 `7936eab0e26d5e088d0407433c7e4adfb810f38a`。另有套件說明與清單，共 236 件。封裝工具直接讀取 Git 的原始檔案位元組，不會掃入工作空間、未提交的檔案、個人目錄或已編譯的二進位檔。ZIP 固定檔名排序、時間及權限，不做壓縮。

```text
python -I -B scripts/m19_scorer_kit.py build --archive scorer-copy.zip
python -I -B scripts/m19_scorer_kit.py verify --archive scorer-copy.zip --sha256 ce53d940d49b0552988f3ca0d32808e3a007fdeca62e5636d80f2dc540f74100
python -B -m unittest tests.test_m19_scorer_kit
```

Linux 請用 `python3`。Windows 與同機 WSL2 各從 Git 重建一次，ZIP 逐位元相同。另驗證了變更原生或 CLI 檔案、夾帶檔案、重複及越界路徑、錯誤外部摘要、重用目的地均會被拒絕。這些結果只證明套件內容和解壓行為，不表示兩端各自編譯的原生程式應有相同摘要。此套件僅供本機研究，不會切換正式通道。
