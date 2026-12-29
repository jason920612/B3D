# 里程碑與驗收證據索引

核對範圍為[開發計畫](ROADMAP.md)的 P01 到 P13 與[端到端驗收矩陣](ACCEPTANCE.md)。單次示範只證明指定的情境。下表中的檔案相對於開發目錄，使用者安裝包不含本機工作空間、原生編譯器及驗收輸出。

## 跨階段追溯

| 工作 | 驗收重點 | 可檢視的證據 |
|---|---|---|
| P01 操作入口 | A01，獨立程序探索、旗標與 stdin 等價，檔案請求另有 CLI 自動測試 | `demo/m3/creative/report.json`、`tests/test_cli.py` |
| P02 版本與資產 | A06、A07、A13，跨程序保留世界版本、覆寫與引用，拒絕同世界舊計畫 | `demo/report.json`、`demo/m5/plan/report.json`、`demo/m2/assets/report.json` |
| P03 首個引擎 | 背景建立、重開和重拍指定視角。跨發行包 GUI 另由 P13 驗證 | `demo/scene-check.json`、`tests/test_engine.py` |
| P04 任務基礎 | 受理後續查、冪等、取消與重試。A12 另檢查發布前後的程序中斷 | `tests/test_tasks.py`、`tests/test_batch_flow.py` |
| P05 城市重建 | A05、A06、A07，人口變動、世界間互不干擾、過期計畫與重規劃 | `demo/report.json`、`demo/scene-check.json`、`demo/m5/plan/report.json` |
| P06 共同創作 | A04、ENG-03，兩位 CLI 操作者和 GUI 變更、保存衝突候選、局部撤銷 | `demo/m2/collab/report.json`、`demo/m5/plan/report.json` |
| P07 大量場景 | A09，真實 Blender 用兩個程序建置兩個世界。每批 100 個目標的故障測試採受控引擎及真實 SQLite | `demo/m2/batch/run-9zw5n1tr/report.json`、`tests/test_batch.py` |
| P08 世界組合 | A13，跨世界共享外牆資產、個別覆寫、追蹤同步及缺件隔離 | `demo/m2/assets/report.json`、`demo/m2/journey/report.json` |
| P09 原生操作 | A01、A03，幾何、放置、量測與匯出。原生能力應以場景實際引擎查詢 | `demo/m3/creative/report.json`、`demo/m3/showcase/report.json` |
| P10 自訂工具 | A10，獨立 CLI 尋找道路生成器、以舊版鎖重播網格和重建雙區場景，再回退工具版本。M5 另加入世界自訂工具網格綁定與重建 | `demo/m3/tools/provenance/report.json`、[世界工具](M5_WORLD_TOOLS.md) |
| P11 模擬 | A08，從第 72 幀檢查點續算，與完整求值及原生場景動畫互相比對 | `demo/m3/simulation/verified/report.json` |
| P12 引擎開發 | A11、ENG-04、ENG-05，核心節點與原生擴充分別驗收。候選啟用及回退期間既有渲染保持原版 | `demo/m4/core/report.json`、`demo/m4/extension/report.json` |
| P13 發行與版本共存 | A02、ENG-01、ENG-02、ENG-06、ENG-07，兩種安裝與跨版本操作須按個別環境判讀 | [M5 交付邊界](M5_INTERFACES.md)、[驗收紀錄](PROGRESS.md) |

## 補驗 A07 與 ENG-03

在開發目錄用 Windows、Python 3.11 與可用的本機 Blender 執行 `python scripts/plan_check.py`。每次都建立新工作空間。首次輸出在 `demo/m5/plan/`，再跑時另建 `run-*` 子目錄。`cli.jsonl` 保存每個獨立程序的請求及回應，`a07.json` 保存重規劃結果，`report.json` 另含 GUI 衝突與解決紀錄。

| 案例 | 實際輸入與結果 |
|---|---|
| A07 | B3D 0.5.0、Blender 4.5.18。以 1,000 人和 35° 建置。同版規劃 1,200 人和 50° 兩項獨立修改。先發布 50° 後，舊人口計畫回報 `REVISION_CONFLICT` 並指明不同世界版本。重規劃後保留 50°、1,200 人及 12 棟樓。兩個歷史版本的原生檔與預覽摘要均未變。 |
| ENG-03 | 在 Windows 獨立桌面開啟真實 Blender GUI，使用計時器把相機正交比例調至原本的 1.125 倍。另一個 CLI 以舊版本將同欄位改成 0.75 倍。系統記錄兩方數值與操作者，拒絕直接覆蓋。選擇保留 GUI 修改後，視窗中正交比例仍為 1,899.4193，基準約為 1,688.3727。已發布的原生檔及預覽摘要未變。 |

此處使用程式操作真實 GUI，沒有接管使用者的桌面。跨機發行能力的判定另依 M5 安裝驗收，不能由同一主機的兩個終端推論多機部署已經完成。
