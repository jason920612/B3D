# 讓 AI 改寫 NPC 避障評分器

假設行人前方偏左有一輛停著的車。行人是否應該提早繞開？[候選原始碼](clearance.cpp)把距離不足時的懲罰係數從 10 降到 1，預期減少繞行。宿主仍會先剔除預測會碰撞的速度。請檢查實測軌跡，再判斷這種取捨適不適合你的世界。

## 準備

在經核對的研究套件根目錄執行。需要 Python 3.11 以上、CMake 3.25 以上、Ninja、C++23 工具鏈。Windows 使用 Visual Studio 2022 x64 開發者終端和 Windows SDK。Linux 使用 Clang 和 OpenSSL 開發檔。編譯及執行本機原生程式具有目前帳號的權限，只能使用信任的程式和工作目錄。

## 1. 先看差異

以下以 Windows PowerShell 為例。Linux Bash 將 `python` 改成 `python3`。兩端的 `../study-one` 都要是套件外尚未建立的路徑。Windows 請選較短的路徑，留空間給 CMake 的子目錄。

```text
python -I -B examples/scorer/study.py plan ../study-one
```

程式會建立獨立工作空間，依次呼叫 `game.research.source`、`game.research.patch` 和 `game.research.plan`。結果在 JSON 的 `result`。核對基準來源、`diff` 及 `affected_tests`。這一步不執行候選。

若要提出自己的版本，將 `clearance.cpp` 複製到套件外，修改 `b3d_clearance_score` 後另建計畫。請保持 [C 介面](../../game/npc/steer_policy.h) 與登錄資料不變。評分須為有限、非負且小於 10²⁰ 的數值。每次選擇一個新的工作空間。

```text
python -I -B examples/scorer/study.py plan ../study-two --candidate ../my-score.cpp --hypothesis "Avoid turning for distant obstacles"
```

## 2. 編譯已核准的候選

以下以第一個工作空間為例。將 `PLAN_ID` 換為 `research_plan_id`。獨立確認這一整份候選原始碼可執行後，將 `APPROVED_SHA256` 換為核准的 `candidate_source_digest`。單檔 SHA-256、靜態庫摘要和策略版本鎖不能替代整份來源的摘要。不要把尚未審閱的輸出直接接到編譯命令。

```text
python -I -B examples/scorer/study.py build ../study-one --plan PLAN_ID --approved APPROVED_SHA256
```

基準和候選各有獨立的建置目錄。保存回傳的 `build_id`。若編譯失敗，先檢查回覆中的診斷，再用新工作空間提出修正。避免對同一份計畫反覆啟動建置。

## 3. 另開程序比對

沿用相同工作空間、計畫和核准摘要，把 `BUILD_ID` 換為上一步的候選識別碼。

```text
python -I -B examples/scorer/study.py validate ../study-one --plan PLAN_ID --build BUILD_ID --approved APPROVED_SHA256
```

請分開判讀命令是否完成、行人選擇了什麼速度，以及是否取得採用資格。此研究只涵蓋指定避障案例，無法證明整個 NPC 系統的正確性或效能。探索結果保留 `eligible=false`，不會安裝到 Jetty 或切換發行通道。

[study.py](study.py) 以 JSON 呼叫公開 CLI，僅對指定的子程序提供核准摘要。其他 AI 也可從套件根目錄用 `python -B -E -s -X utf8 -m b3d schema game.research.source --json` 開始探索，並透過 `execute --stdin --json` 提交操作。來源請選 `modules=["npc_clearance"]`，驗收組為 `npc_clearance_v1`。
