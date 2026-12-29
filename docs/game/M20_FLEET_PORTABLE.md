# 用 b3d-fleet 管理本機多組世界

Windows x64 或 Linux x64 下載對應的工具 ZIP，核對可信管道提供的 SHA-256 後完整解壓。請保留同層的 `_internal` 和 `licenses`。工具內含執行環境，不需安裝 Python、Blender 或其他 B3D 工具。Linux 以 Ubuntu glibc 2.43 測試，若解壓程式未保留權限，在工具目錄執行 `chmod +x b3d-fleet`。

完整解開 [Headland 離線 ZIP](DELIVERY.md)，保持 `dist/B3D-M20-preview-9a535727/index.json` 和相鄰的專服壓縮檔原樣。在同一層解開控制器 ZIP，壓縮檔自帶 `b3d-fleet` 子目錄。以下從能同時看見 `PLAY.md`、`dist` 和 `b3d-fleet` 的目錄開始。若兩者放在不同位置，改用各自的絕對路徑。資料根限自己讀寫，首次建立用新路徑，後續操作沿用同一根。工具只會啟動目前平台的本機專服。

## Windows PowerShell

```powershell
$tool = (Resolve-Path ./b3d-fleet/b3d-fleet.exe).Path
$index = (Resolve-Path ./dist/B3D-M20-preview-9a535727/index.json).Path
$root = Join-Path $env:LOCALAPPDATA 'Headland65'
$pin = '8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975'
$rid = '9a53572771c1e8e9768a794152fed574702f5ee969bc853613c409c80dc4c660'
& $tool capabilities
& $tool --root $root init --index $index --index-sha256 $pin --count 65 --workers 2
& $tool --root $root run --key first --expected-release-id $rid --ticks 3
& $tool --root $root run --key tail --expected-release-id $rid --ticks 4 --target world-64
& $tool --root $root inspect --limit 13 --cursor 52
```

## Linux Bash

```bash
umask 077
tool="$PWD/b3d-fleet/b3d-fleet"
index="$PWD/dist/B3D-M20-preview-9a535727/index.json"
root="$HOME/Headland65"
pin=8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975
rid=9a53572771c1e8e9768a794152fed574702f5ee969bc853613c409c80dc4c660
"$tool" capabilities
"$tool" --root "$root" init --index "$index" --index-sha256 "$pin" --count 65 --workers 2
"$tool" --root "$root" run --key first --expected-release-id "$rid" --ticks 3
"$tool" --root "$root" run --key tail --expected-release-id "$rid" --ticks 4 --target world-64
"$tool" --root "$root" inspect --limit 13 --cursor 52
```

前兩組各 32 個世界停在 tick 3，第三組的 world-64 停在 tick 7。重送相同的 run，成功項目不會再推進。新的操作使用新鍵，變更索引或版本時請先取得新發行的可信摘要與版本 ID。請勿以臨時算出的摘要取代可信值。

## AI 批次操作

* 總數由儲存與運算資源決定。用 `--stdin` 取代 `--count` 可逐行提供一個 JSON 字串作為世界名稱。每組最多 32 個世界，同時最多 32 組，依主機負載選擇 `--workers`。
* run 省略 `--target` 時操作全部，可重複指定該參數選取多個世界。加 `--max-groups 1` 可分次派送。檢查 `result.pending` 和 `result.failed`，尚未完成時用相同 key、版本、步數與目標續跑。每組各自提交，部分失敗時已完成的組仍然保留。
* `inspect --key first --limit 13 --cursor 0` 查指定操作，省略鍵查看各世界當前狀態。用 `result.next_cursor` 接下一頁，直到 null。取消未完成項目時執行 `cancel --key first --expected-release-id` 並接上版本 ID。取消不會復原已提交的世界。
* 工具使用本機檔案權限，不提供跨機調度、升權或發行服務。備份前先等所有操作退出，保留完整資料根及原路徑。
