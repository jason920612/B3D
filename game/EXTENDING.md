# M8–M20 模組接入

從專案根執行 scripts/build_game.ps1 -Modules assets,physics,play，依需要指定子集。由 build20 組負責 CMake 與 scripts/build_game.ps1，產物 .runtime/game/build/b3d-game.exe。自行驗證用 -BuildDir .runtime/mXX/check，勿搶共用建置鎖。各組維護 game/<name>/module.cmake，使用 target_sources(b3d_core PRIVATE ${CMAKE_CURRENT_LIST_DIR}/xxx.cpp)，可另建測試目標並 add_test。巨集 B3D_HAS_ASSETS 等由建置自動定義。使用 game/ 為 include 根，包含 "src/api.hpp"。C++23，namespace b3d::<name>。

每組 game/<name>/module.hpp 宣告
```cpp
#pragma once
#include "src/api.hpp"
namespace b3d::assets {
bool handles(std::string_view operation);
J operation(const Path& root,const J& request);
}
```
以自己模組名替換 assets。中央 extensions.cpp 分派整筆原生操作。J 是 nlohmann::json。收到完整 protocol 1.0，回 result 物件（多目標含 items），失敗 throw Error(code,message,details)。root 已按 workspace/branch 隔離，持久狀態用子目錄。長工作可用既有 Python CLI --async。互動遊戲請在獨立玩家程序運行，不讓 CLI 常駐成為必需依賴。協調跨模組呼叫，禁止依賴未啟用的後續模組。模組順序 assets, physics, play, lighting, world, animation, npc, network, advanced, effects, editor, trial, release。每組負責該章指定操作，play.start/stop 由 play，play.capture 由 assets。物理與後續玩法對接請向 play10 取得 tick 與內容擴充介面。

Python CLI 依 b3d/GAME.md。每組編輯 b3d/game_commands_m8.py 等自動登錄檔，與 cli7 對接。若需 Python 前處理（例如呼叫 Blender），直接與 cli7 協調 hook。測試、文件、證據按章分開存放。保留 M6/M7 獨立建置。以實際整合與可重現案例驗收，未驗項目必須明列。
