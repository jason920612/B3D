# M20 Windows 可攜建置與來源路徑

[M20-A05](M20.md) 要求兩份隔離建置的差異能逐檔說明。原 Foundry 候選實測發現編輯器啟動器內有開發專案的絕對路徑。另有 MSVC 編譯的匿名命名空間識別字隨來源檔的絕對路徑改變，影響宿主及安裝器內的執行時型別名稱。

## 使用範圍

[發行編譯流程](../../scripts/m20_tide.py)在 Windows 使用 `-DB3D_PORTABLE_RELEASE=ON`。同一個 CMake 開關適用於玩家、編輯器、宿主和專服建置。開啟時會將來源與輸出根分別映射為 `game` 與 `build`，編輯器只會執行同目錄下的 `python/python.exe` 和 `game/editor/launcher.py`。缺少啟動腳本時回報 `CAPABILITY_UNAVAILABLE`。獨立 Windows 安裝器另在自己的 CMake 專案套用相同的路徑映射。

一般開發組態預設關閉此開關。可攜檔案齊備時仍會優先啟動隨附的 Python，開發目錄只有執行檔時則使用編譯時的工作樹與系統 Python。請將發行與開發組態分放在不同的建置目錄。

## 隔離回歸

測試使用 Foundry 的 494 份來源快照，另套用本節的建置修正。快照來源 SHA-256 為 `28fc64e27e219515f650576d23ee32f4e17dc16fdac8fbd572b66c03f4aa6c7b`，不含這次修正。以 MSVC 19.44、Ninja 和 Release 組態，在根目錄名稱長度不同且其中一個含空格的兩份副本逐次建置。兩份均逐檔比較完整位元組，未剔除任何 PE 區段。

| 受測檔案 | 兩份相同的 SHA-256 |
|---|---|
| `b3d-editor.exe` | `5901e540c851ceabee0df7d4a0c8d17f2e6a01bf75f9aba032f7c38ebe5431de` |
| `b3d-install.exe` | `04aa47e4dc983e9214a695e6e800a9ee877023dbc4296cf350e357d8b98e098d` |
| `b3d_counter_v1.dll` | `feb6d519882eed4c70078300f879150c282190b458837fe488c0cb8db6883cdc` |
| `b3d_counter_v2.dll` | `c8ef94e4ab687c8d2946f716ca74918154e9f569d28885b022467deb6a801163` |
| `src/host.cpp.obj` | `cd0430f1993486d7fdf681776e95d922a08b6469763e97c3ab8e692e87fb1b45` |

先在兩份未配套的發行版啟動器執行 `capabilities --json`，均以結束碼 1 回報缺件。再將一份啟動器、同版編輯器來源和 Breakwater 的 Python 執行環境移入含中文及空格的獨立目錄。完整可攜版與另建的開發版從第三個工作目錄啟動，操作目錄 JSON 完全一致，皆為 18 個面板、132 項操作。

## 重測方式

準備兩個新專案副本和新的建置目錄。以下為每份副本各執行一次的 PowerShell 範例。工具環境使用 Windows x64 Visual Studio 2022 Build Tools、CMake 與 Ninja。編輯器測試只開啟 `editor` 模組。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$win = '.runtime/portable-check/win'
$installer = '.runtime/portable-check/install'
$dev = '.runtime/portable-check/dev'
$argsCommon = @('-G','Ninja','-DCMAKE_BUILD_TYPE=Release','-DBUILD_TESTING=OFF',
                '-DB3D_MODULES=ON','-DB3D_MODULE_LIST=editor')
cmake -S game -B $win @argsCommon -DB3D_PORTABLE_RELEASE=ON
cmake --build $win --parallel 1 --target b3d-editor
ninja -C $win -j1 CMakeFiles/b3d_core.dir/src/host.cpp.obj
cmake -S game/release/install -B $installer -G Ninja -DCMAKE_BUILD_TYPE=Release -DB3D_INSTALL_FAULT_TEST=OFF
cmake --build $installer --parallel 1 --target b3d-install
cmake -S game -B $dev @argsCommon
cmake --build $dev --parallel 1 --target b3d-editor
& "$dev/b3d-editor.exe" capabilities --json
python -B scripts/package_m18.py --build $win
& "$win/editor-dist/b3d-editor.exe" capabilities --json
Get-FileHash "$win/b3d-editor.exe","$installer/b3d-install.exe","$win/b3d_counter_v1.dll","$win/b3d_counter_v2.dll","$win/CMakeFiles/b3d_core.dir/src/host.cpp.obj"
```

以上測試涵蓋兩個執行檔、兩個模組與一個宿主物件檔。完整宿主、圖形玩家、網路程式、八包及其他編譯器仍須依各版發行紀錄重測。先前 Foundry 原包的重編差異保留原判定。
