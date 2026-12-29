# 編輯器連線與狀態串流

[多世界訂閱試驗](M20_EDITOR_WORLDS.md)另驗證同名玩家的操作隔離、關閉單一世界後的持續推送與最後存檔。

## 發行產物

從 Seawall 升級的候選以 `scripts/m20_tide.py capture --name <新名稱> --profile breakwater --previous seawall` 選定配置。兩平台編輯器需同時包含 `network` 和 `world`。在 [Seawall 建置流程](M20_SEAWALL_BUILD.md) 的基礎上，後續編輯器與專服要使用同一份網路、物理、世界與遊戲模組來源，並比對編譯時的 `B3D_NET_BUILD`。先前版本的原包清單不受影響。

| 產品 | 連線執行檔 |
|---|---|
| 編輯器 | `.runtime/game/build/b3d-game.exe` 旁放置獨立編譯的 `b3d-server`，Windows 副檔名為 `.exe` |
| 玩家 | 僅 `b3d-client` |
| 專服 | 僅 `b3d-server`，與同平台編輯器內的專服 SHA-256 相同 |
| SDK | 不帶上述兩個程式 |

Linux 的編輯器宿主雖取名 `b3d-game.exe`，內容是 Linux ELF。Windows 和 Linux 都由宿主從相鄰位置啟動專服，不需要先安裝常駐服務。遊戲狀態及回復點屬於指定工作區。測試產生的連線狀態和端點檔案均不加入產品。

## 驗證方式

新候選的 `probe` 在同平台的編輯器解壓目錄內載入共用的 `game.editor.client.Client`，由 CLI 反射表確認 `game.net.stream`，再在全新私有工作區執行下列操作。

1. 以 `game.net.start` 在回送位址及自動分配的埠啟動專服。使用與預設專服驗收相同的世界參數。種子、NPC 開關與其他模擬設定都可能改變交握摘要。
2. 以 `game.net.join` 建立獨立的玩家與觀眾連線。每個連線都用自己的 `caller`、`authority_epoch` 和 `connection_id` 呼叫 `game.net.stream`，訂閱三步。
3. 等到兩次 `game.net.inspect` 都看到 `streaming=true`，由擁有者以 `game.net.step` 推進三步。每個訂閱都要依序收到 1、2、3，各自第三步的 `applied_digest`、`server_digest` 和 `resync=true` 所得的 `packet.visible_digest` 都須一致。
4. `game.net.stop` 須在相同專服程序完成檢查點及關閉。輸出不含端點、連線識別碼或憑證。

若只測串流，從專案根目錄執行下列命令。新報告拒絕覆寫舊證據，整套 `probe` 已包含同一項驗收。

```powershell
$name = 'example01'
python -B scripts/m20_tide.py stream --name $name
wsl -d Ubuntu --exec python3 -B scripts/m20_tide.py stream --name $name
```

每平台報告位於 `evidence/editor-stream-windows.json` 或 `evidence/editor-stream-linux.json`。整合驗收會將報告中的執行檔摘要與實際封裝比對，並核對發行索引的六欄交握資料。
