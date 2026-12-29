# M14 角色意圖與物理對照

[原生角色控制器](../../game/physics/character.cpp)由 JSON 入口與原生批次共用。兩種路徑都保留膠囊掃掠、移動平台速度、坡限、台階、支撐面、碰撞衝量和接觸點。靜態或移動的直立膠囊若水平掃掠區間確定不交疊，會先排除。其餘候選仍執行連續碰撞查詢。

[角色移動](../../game/play/npc_motion.hpp)的 `NpcMotion` 保存原生身體及最新控制器回饋。單人呼叫 `apply_npc_move`，同場景批次呼叫 `apply_npc_moves`。授權失效、死亡、腳本接管或動作逾期時不採用輸入速度，仍更新重力及支撐面。共用可推動剛體時按穩定順序執行，以免改變衝量順序。相互獨立的場景可並行。需要檢查結果時才呼叫 `CharacterMotion::write` 序列化。根位移及跳躍保留原有入口。

## 功能對照

```powershell
$dir = '.runtime/m14/check'
.\scripts\build_game.ps1 -Headless -Modules physics,npc -BuildDir $dir -Jobs 1 -Target b3d-game,m14_motion_test
& "$dir/m14_motion_test.exe"
$env:B3D_M9_EXE = "$dir/b3d-game.exe"
$env:B3D_M14_EXE = $env:B3D_M9_EXE
python -m unittest tests.test_m9_character tests.test_m14_behavior.Behavior.test_a01 tests.test_m14_behavior.Behavior.test_a05 -v
& "$dir/m14_motion_test.exe" --benchmark
```

在 Windows x64、MSVC Release、嚴格浮點設定下實測。
 
- [原生測試](../../tests/test_m14_motion.cpp)以 9 個場景各 90 步核對位置、速度、接地、接觸點、移動平台、動態推力與完整控制器，包含超高速側向穿越、旋轉偏移膠囊和空中落地。另 160 步核對跳躍事件與根位移。獨立編譯原版 `character.cpp` 時將符號改名為 `character_reference`，測試程式加 `B3D_M14_COMPARE` 與新版共同連結。兩路的 970 步資料一致。原始檔 SHA-256 為 `2C760C86FA39A60DB154EAC84DF82B548002AC08B64F77C9E50EB96C897078A1`，獨立對照程式為 `.runtime/m14/motion/compare.exe`。未搭配舊版符號的日常 CTest 比較的是現版原生與 JSON 入口。
- 另以單工作建置執行 M9 平台跳躍、根位移與推力、坡限、台階與淨高四項測試，以及 M14-A01、A05，六項通過。M14 的 33 筆請求與回應和原始全模組紀錄逐筆相同。新紀錄在 `.runtime/m14/motion-results/`。
- 單執行緒對照每輪 1,000 人次。每人面對同一地面及兩側靜止膠囊，兩種入口每步交換執行先後。暖機 4 步後量測 30 步，各步均核對位置和接地。現版 JSON 控制器 p50 / p95 為 16.7617 / 20.8190 ms，原生批次為 1.4514 / 1.9938 ms。沒有納入導航、分級、互動或整城排程，不能判定 M14-A06。原始樣本在 `.runtime/m14/motion/measurement.json`，執行檔 SHA-256 為 `686B9E66BDBB04AC1A7EF520609716CD08C62A3BA46518E261000C3660EAD44C`。
