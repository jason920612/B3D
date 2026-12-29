# M20 線上更新的信任與版本檢查

`b3d.m20_trust.resolve` 負責更新前的信任決策，交由 `b3d.m20_update` 在獨占更新快取時呼叫。適用於本機已獲授權的候選，不會授予發行權限。原有離線安裝與啟動流程不需要連線。

## 需要哪些資料

- `--repository` 指向倉庫根網址。一般連線使用 HTTPS，只有本機回送接受 HTTP。本機測試可用 `http://127.0.0.1:<port>/beacon`。倉庫根下分為 `metadata/` 與 `targets/`，網址不可含身分資料、查詢參數、片段、跳轉路徑或百分比編碼。此信任層直接連線，不預設採用環境變數的代理，也不跟隨重新導向。
- `--root` 與 `--root-sha256` 分別提供初始公開信任根檔案及其預先受信的 SHA-256。部署者須經獨立可信管道取得這兩個值，不能把未驗證下載的根和同次下載附帶的摘要視為可信來源。更新器不需要簽署私鑰。
- `--cache` 指向本機使用者獨占的目錄，保留跨次更新的信任狀態。同一信任根的鏡像必須沿用這份快取，變更倉庫網址不會重設接受過的版本。移除整個快取會失去本機歷史，不能用清除狀態來處理驗證失敗。
- `--product` 選擇 `player`、`server`、`editor` 或 `sdk`。平台由更新器判定。執行 `python -m b3d.m20_update update --help` 查看安裝工具、版本與目的地等必要參數。

## 核對順序

1. 核對公開根的固定摘要，傳入官方 `Updater` 的 `bootstrap` 參數。每次解析都呼叫 `refresh()`，由 python-tuf 核對已簽署的 root、timestamp、snapshot、targets 及必要的委派紀錄。相同快取不能由多個更新器並行寫入。[官方 Updater 文件](https://theupdateframework.readthedocs.io/en/latest/api/tuf.ngclient.updater.html)
2. 信任根更新沿用 TUF 的逐版簽章和時效規則。已驗證的中繼資料保存在 `trust/metadata/`，`trust/trust.json` 記錄初始根摘要和四個角色已接受的版本。更新中缺少已記錄的角色資料、版本倒退或更換初始根均停止。系統時鐘必須可信。[TUF 官方規格](https://theupdateframework.github.io/specification/latest/)
3. 以 `get_targetinfo("index.json")` 取得已驗證的長度與 SHA-256。索引必須介於 1 位元組和 16 MiB 之間。快取命中仍要重新核對長度和摘要。核實索引內容的 `release_id`，再找出唯一對應平台與產品的封裝，要求封裝名稱、長度、SHA-256 與簽章涵蓋的目標資料一致。
4. 完成後才將新索引原子寫入 `trust/indexes/<索引 SHA-256>/index.json`。若使用一致快照，下載檔名帶有封裝 SHA-256 前綴。信任層回傳索引路徑、索引摘要、封裝紀錄、下載 URL 及含角色版本的診斷資料。這一步尚未下載封裝。下載與準備安裝時仍要驗證實際位元組。
5. 錯誤的參數回 `INVALID_ARGUMENT`，信任驗證拒絕回 `PERMISSION_DENIED`，無法連線或寫入快取回 `EXECUTION_FAILED`。任何一步失敗都不交付封裝 URL。要授權使用舊內容，應由發行方另行簽發新版本的中繼資料，保留既有版本紀錄。

通訊層依 [FetcherInterface](https://theupdateframework.readthedocs.io/en/latest/api/tuf.ngclient.fetcher.html) 提供限制重新導向的下載行為。倉庫中繼資料與目標驗證由 [python-tuf](https://pypi.org/project/tuf/) 負責。更新器的依賴與套件摘要見原始碼的 `scripts/requirements-m20-updater.txt`，可攜包內附同一份 `requirements-m20-updater.txt`。

## 本機重驗

在已有 `.runtime/m20/{graphics,harbor,beacon}/packages` 三份候選的 Windows x64 工作樹執行，使用獨立 Python 3.11 環境。

```powershell
python -m venv .runtime/m20/tuf-venv
$python = '.runtime/m20/tuf-venv/Scripts/python.exe'
& $python -m pip install --require-hashes -r scripts/requirements-m20-updater.txt
& $python -m unittest tests.test_m20_trust -v
```

已用 `tuf==7.0.1`、`securesystemslib==1.6.0`、`cryptography==51.0.1`、`urllib3==2.8.1` 通過六項測試。每次建立臨時 Ed25519 測試簽署者，私鑰留在該程序，測試使用本機回送 HTTP。三版依序更新並驗證相同索引可重用，切回舊鏡像會被拒絕。未簽、無效簽章、過期、錯誤初始根、重新導向、非回送 HTTP、索引長度改變、快取損壞和缺少角色檔案均被拒絕。另以有效簽署的目標清單，分別讓封裝大小及摘要與發行索引不符，兩者均未發布索引。

未提供本機候選或測試套件時，相關整合案例會標記略過。另以 `tests/test_m20_root_rotation.py` 在同一份初始根摘要與快取上完成 v1 到 v3 兩代輪替，鏡像可繼續更新角色至 v4，切回舊版遭拒絕。缺少前代簽章時拒絕接納新根，原資料仍可用。獨立更新器的 HTTPS 與實際安裝見 [操作指南](M20_UPDATE.md)。未連線正式倉庫或線上簽署服務。
