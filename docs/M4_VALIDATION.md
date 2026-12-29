# M4 · 引擎驗收與同場景比較

從專案根目錄執行，使用已初始化的工作空間。候選須先由 `engine build` 建立。將範例中的建置 ID 換成建置結果的實際值。

```powershell
$ws = '.\engine-workspace'
$candidate = 'sha256:請替換為候選建置識別'
.\b3d.cmd engine test official --suite smoke --workspace $ws --json
.\b3d.cmd engine test $candidate --suite city-node --workspace $ws --json
.\b3d.cmd engine compare --engines "official,$candidate" --workspace $ws --json
.\b3d.cmd engine inspect $candidate --workspace $ws --json
```

比較現有的 Studio 場景時，改用下列指令。背景受理後，另一個終端可以憑工作空間及任務 ID 續查。

```powershell
$job = .\b3d.cmd engine compare --engines "official,$candidate" --scene Studio --workspace $ws --async --json | ConvertFrom-Json
.\b3d.cmd task get $job.result.task_id --workspace $ws --json
```

## 驗收規則

| 套件 | 直接檢查的能力 |
|---|---|
| smoke | 以背景 Blender 建立公尺制、邊長 2 公尺的立方體。獨立程序重新開啟，核對永久識別、尺寸、拓撲及面積。再由 B3D 一般場景橋接讀回，核對物件身分及原檔摘要 |
| city-node，extension | 先執行基本檢查，再驗證已註冊的 `mesh.b3d_road`。建立 6 × 10 公尺直道，核對 10 點、4 面、60 平方公尺、屬性及邊連接。另以非零彎曲量測試兩端與中段位移，重開後再檢查 |
| city-node，含原生節點的 release | 基本檢查通過後，由[核心驗收腳本](../examples/engine/core/probe.py)建立含 `GeometryNodeB3DRoad` 的幾何節點圖。驗證三車道 252 平方公尺，切換為四車道後重算，還原、保存，再用第二個程序開檔重新求值。需要能讀取專案的驗收腳本 |

擴充建置和指定 `required_suite=city-node` 的核心建置均強制使用對應專項。要求 smoke 也不能跳過。任務成功後以 `engine inspect` 的 `validation` 確認最近一次結果和套件名稱。取消不產生可啟用的驗證紀錄。比較本身不授予候選啟用資格。未偵測到道路節點的官方引擎使用 smoke。

## 如何判讀比較

未指定場景時，由第一個建置生成一份立方體基準檔。指定 `--scene` 時，工作受理即鎖住一般場景或城市基礎建置的版本和原件摘要。城市目前不另外疊加協作日誌。各建置依序使用相同副本，啟動時停用自動執行並隔離偏好設定。可比較工作空間內自足的原生檔，含外部相對路徑的資料應先封裝。

- `engines` 記錄實際建置 ID、版本、能力、幾何摘要、場景指標、日誌與單次啟動加量測耗時。耗時受機器當下負載影響，只作診斷。
- `equivalent` 比較該幀的物件、求值網格、變換、材質槽名稱、燈光、鏡頭及時間指標。它不驗證逐像素畫面、材質節點內部、整段動畫或所有 Blender API 的一致性。
- `differences` 分列 `metrics` 與 `capabilities`，道路能力增加但基準立方體未變時，`equivalent` 仍為 true。比較指令執行成功與結果等價是兩個獨立條件。
- 驗收與比較皆在工作空間的 `.b3d/forge/validation` 下建立新目錄。可依 `report` 取得 JSON 證據，失敗時查看錯誤明細與相應步驟的 `blender.log`。任何待執行的建置、橋接與原始碼都必須是本機受信任內容，獨立程序與暫存目錄不提供作業系統級的安全沙箱。
