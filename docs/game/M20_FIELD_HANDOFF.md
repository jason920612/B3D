# M20 單產品外機交接包

管理端可用 [m20_field_handoff.py](../../scripts/m20_field_handoff.py) 從完整離線包和核准的四產品補充工具包，為一個平台的一種產品產生單獨 ZIP。管理端需 Python 3.11 以上及專案原始碼。測試機只需該產品的[現場驗收環境](M20_FIELD_GUIDE.md)。每個任務自行選用目的檔名，可並行準備不同任務。

Inlet 的八份 ZIP 已在 `dist/B3D-Inlet-field-c2404663/` 完成[逐包複核](M20_INLET_HANDOFF.json)。檔名為 `產品-平台.zip`。這一步只確認內容，尚未送往外機、簽署或取得獨立驗收資格。

## 產生及複核

請從管理者另行取得兩個可信 SHA-256。以下使用 [Inlet 離線包](DELIVERY.md)與 `c1879b11` 版工具，從專案根目錄執行。輸出目錄須事先建立。換版本時，路徑及對應的摘要要一起更新。

```powershell
$inputs = @(
    '--offline', 'dist/B3D-M20-offline-c2404663.zip',
    '--offline-sha256', '12dfbe4f1277d16cd76863ce313a9c7baab66b56595b01a9ae0f1c12b381514f',
    '--tools', 'dist/B3D-M20-field-plus-c1879b11.zip',
    '--tools-sha256', 'c1879b110d6cc4d14d4a67f7983b10c033720288152f14069c0dcbe902678f6b',
    '--platform', 'windows-x64', '--product', 'editor',
    '--destination', 'dist/inlet-editor-windows-field.zip'
)
python -I -B scripts/m20_field_handoff.py @inputs
if ($LASTEXITCODE) { throw 'Packaging failed' }
python -I -B scripts/m20_field_handoff.py @inputs --verify
if ($LASTEXITCODE) { throw 'Verification failed' }
```

平台可選 `windows-x64`、`linux-x64`，產品可選 `player`、`server`、`sdk`、`editor`。以 `--help` 查詢旗標。成功時傳回 JSON 的 `result`，含 `release_id`、`index_sha256`、`artifact_id`、`handoff_sha256`、兩項輸入摘要及位元組數 `size`。建立模式拒絕已存在的檔案。複核時會從兩份可信原件重建預期 ZIP，逐位元組比對指定檔案，不覆寫目的地。重壓縮、換產品、換工具或加檔都會得到 `handoff_mismatch`。若更新了產生工具，複驗舊交接包時請使用原先的工具版本。

## 現場流程

交接 ZIP 恰有五件內容。原始 `packages/index.json` 仍描述八格，`packages/` 下只另附本輪指定的一份原封產品。另有未變更的 `field-plus.zip`、單格操作說明 `FIELD.md` 和 `SHA256SUMS`。不附建置機量測、挑戰、帳號、私鑰或其他七份產品。請保留完整管理端輸入，核對編輯器內嵌專服時仍需同版專服原包。

1. 管理者依[外機登記流程](M20_INDEPENDENT.md)確認授權與設備，另發匿名代號及一次性挑戰碼，經可信途徑提供交接 ZIP、工具和索引的摘要。
2. 現場先核對交接 ZIP，再按 `FIELD.md` 操作。編輯器使用 `--editor-extra`，同一輪收集[視窗與串流](M20_FIELD_EDITOR.md)。共用機器務必加上共用主機選項。[跨機配對](M20_FIELD_NETWORK.md)另有單獨委派。
3. 保留原始紀錄，由驗收人員完成簽署、見證、匯入及[資格核對](M20_QUALIFICATION.md)。本工具只在本機建立或比對檔案，不執行包內程式、不傳送、不簽署、不變更通道，`qualified` 與 `external_distribution` 均為 `false`。

## 實測範圍

Windows 以以上兩份實際 ZIP 產生編輯器交接包，22,241,411 位元組，SHA-256 為 `da6f8ece9d0abe5e78e76e8985e13fc9d6004b3f1de0c1966473ff71ba9c9395`。同機 Ubuntu WSL2 用原件複驗成功。另以同版產品及 `c1879b11` 補充工具製作 Linux 專服交接包，2,826,376 位元組，以 `c1879b11` 版工具複驗時正確拒絕。未進行外部傳送或獨立實機採集。

可執行 `python -B -m unittest tests.test_m20_field_handoff` 重跑文字產品的單格選取、原件比對、拒絕覆寫與錯配測試。
