# M20 編輯器獨立視窗與串流採集

本頁適用於含 `scripts/m20_field_editor_extra.py` 的補充工具包。在開發端用下列命令建立新檔。解開後按 `README.md` 或原始碼中的 `M20_FIELD_GUIDE.md` 準備編輯器驗收環境。另見 `M20_FIELD_NETWORK.md` 的玩家與專服配對程序。

```sh
python -B scripts/m20_host_tools.py pack field-plus.zip --all-products --supplemental
```

## 採集

取得獨立固定的工具包與索引 SHA-256、原封編輯器、管理者為本輪 editor 簽發的 64 位小寫十六進位挑戰碼及匿名代號。核對工具包後才執行。只需要該平台原封編輯器和同目錄的 `index.json`。管理端另需同版專服原包來核對內嵌專服。請使用可獨占的測試桌面，視窗需要足夠空間繪製完整模型。Windows 需 D3D12 及 Vulkan，Linux 需 Tk、SDL2 及 Vulkan。兩端採集工具都需要 Python 3.11 以上。

下列是共用主機演練，`index` 是索引檔路徑，`pin` 是索引摘要，`new` 是私人位置尚未建立的新目錄。外部登記的獨立測試機才能省略 `--shared-host`，省略本身不構成資格。不要在有人操作的桌面執行。

```powershell
python -B scripts/m20_host_tools.py run $index $pin $new editor $challenge $alias --editor-extra --shared-host
Get-FileHash "$new/run.json"
```

```sh
python3 -B scripts/m20_host_tools.py run "$index" "$pin" "$new" editor "$challenge" "$alias" --editor-extra --shared-host
sha256sum "$new/run.json"
```

相同的前後環境量測包住基本路燈驗收與補充採集。工具在原封編輯器的暫存副本中，透過產品的 GUI 用戶端和工作區建立一個獨立 Tk 視窗。它在可見的畫布三角形上送入選取、滾輪縮放及中鍵平移事件，記錄四幀視窗內容。只收集該應用程式的網格及操作記錄，不截取其他桌面內容。這是實際 Tk 互動，硬體後端仍需由同輪播放器輸出另驗。

若內附專服，工具在該測試機透過 `127.0.0.1` 啟動專服，分別以玩家和觀戰者訂閱。兩者訂閱都成立後才推進三步，核對讀回並關閉。這項驗收只證明編輯器可使用本機專服串流，不涵蓋跨機連線。

## 複驗與限制

交付 `run.json`、`before.json`、`after.json` 與完整 `host/evidence/`。其中 `editor-extra/` 含 `viewport.jsonl`、`standalone.jsonl`、`canvas.json`。內附專服時另有 `stream.jsonl`、`stream.json`。所有檔案都納入同輪 `SHA256SUMS`。原始資料含暫存路徑、程序及連線識別，限管理端留存。失敗後請換新挑戰和目錄，不得拼接報告。

管理端沿用 `scripts/m20_independent.py` 的實機匯入與複核。它從原包讀回路燈 glTF 頂點與索引，比對 CLI 場景，再依攝影機投影核對每一幀畫布三角形。另從原始請求和回覆核對挑戰、工作區、兩個不同連線、專服程序與世代、握手、訂閱時序、逐步套用摘要、終態及關閉。無需執行交回的任何程式。摘要涵蓋以 `host/evidence/` 為基準的全體補充檔案名稱和各自的 SHA-256。

歷史資料若缺整組擴充，不能取得這兩項補充資格。已啟用擴充卻漏件會被拒絕。舊編輯器未內附專服時，管理端依原包判定是否要求該項。共用機、WSL、軟體圖形或缺少正式登記與見證時，不得授予獨立實機資格。工具包不含授權與簽署材料。
