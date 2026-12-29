# 從兩個 ZIP 建立 AI 研究環境

已有完整 M20 離線包及同版 M19 來源包時，直接用[組裝指令](../../scripts/m20_authoring_setup.py)。它只讀取指定檔案並建立研究目錄，不會執行 ZIP 內的程式、連網、編譯或切換遊戲版本。若只帶了編輯器包與索引，請用[精簡組裝流程](M19_AUTHORING.md)。

使用可信的 Python 3.11 以上版本，從倉庫根目錄執行。目標應為本機私有目錄下尚不存在的子目錄。兩個 ZIP 要各自從可信交付紀錄取得 SHA-256，請勿把未驗證檔案的自算結果當成信任依據。各版摘要見[本機紀錄](M20_LOCAL.sha256)，更新版本時需同時更換兩個檔名及兩份摘要。

## Inlet 套件

Windows 和 WSL2 均成功從離線包與[同版研究套件](M19_INLET.md)組裝出 297 份來源，兩端快照皆為 `02498da7489acbc4f8a6cc08e842e3cb80a542a5b19535c927e083e2d21844b2`。此步驟只組裝檔案。試跑雙世界編譯只需離線包，可直接參考[編輯器指南](INLET_CLI.md)。

```powershell
python -B scripts/m20_authoring_setup.py --offline dist/B3D-M20-offline-c2404663.zip --offline-sha256 12dfbe4f1277d16cd76863ce313a9c7baab66b56595b01a9ae0f1c12b381514f --authoring dist/B3D-M19-lab-c2404663.zip --authoring-sha256 14469e5445075a088dbc493a35af4f0f9d255f43415c554be1ce00e8fb3a1704 --platform windows-x64 --destination lab-inlet
```

```bash
umask 077
python3 -B scripts/m20_authoring_setup.py --offline dist/B3D-M20-offline-c2404663.zip --offline-sha256 12dfbe4f1277d16cd76863ce313a9c7baab66b56595b01a9ae0f1c12b381514f --authoring dist/B3D-M19-lab-c2404663.zip --authoring-sha256 14469e5445075a088dbc493a35af4f0f9d255f43415c554be1ce00e8fb3a1704 --platform linux-x64 --destination "$HOME/lab-inlet"
```

## Estuary 套件

使用完整離線包及[同版研究套件](M19_ESTUARY.md)。Windows 和 WSL2 均組裝出 297 份來源，快照為 `f42ff174b5c789697ded58dc60550db26880b9c51076e88be8fabe7bc64fcb15`。若只是想試用 AI 編譯多個世界，直接使用離線包的 [EDITOR.md](ESTUARY_CLI.md) 與 `two_worlds.py`，無需額外的研究 ZIP。

```powershell
python -B scripts/m20_authoring_setup.py --offline dist/B3D-M20-offline-870b9c65.zip --offline-sha256 a803c5a2b9a36a79df718738bb23e234bad51784085bc5913f17d78e366178ad --authoring dist/B3D-M19-lab-870b9c65.zip --authoring-sha256 838d03dc28e2bd3bccd45e9e7e87ffee0232e7832a3fcab4c8850049a806e622 --platform windows-x64 --destination lab-estuary
```

```bash
umask 077
python3 -B scripts/m20_authoring_setup.py --offline dist/B3D-M20-offline-870b9c65.zip --offline-sha256 a803c5a2b9a36a79df718738bb23e234bad51784085bc5913f17d78e366178ad --authoring dist/B3D-M19-lab-870b9c65.zip --authoring-sha256 838d03dc28e2bd3bccd45e9e7e87ffee0232e7832a3fcab4c8850049a806e622 --platform linux-x64 --destination "$HOME/lab-estuary"
```

## Causeway 套件

請搭配 `M20-offline` 和 `M19-lab`。後者包含驗收收據與內層來源包。只提供 `M19-authoring` 來源包會缺少 `authoring/receipt.json`。Windows 與 WSL2 已各自組裝出 297 份來源，快照摘要一致。另見[十組模組的實編與地形差異](M19_MODULE_HOST_CAUSEWAY.md)。

```powershell
python -B scripts/m20_authoring_setup.py --offline dist/B3D-M20-offline-b9b07bbf.zip --offline-sha256 033126bd9dc92c6b88e4f21ff2d0ae1f49e123c579a08af7d423b83c90c1cc55 --authoring dist/B3D-M19-lab-b9b07bbf.zip --authoring-sha256 db5fed7fb607c8c7d2f6c981ff60d39b6d00c77677e6e650526a76fdc570d1f5 --platform windows-x64 --destination lab-causeway
```

```bash
umask 077
python3 -B scripts/m20_authoring_setup.py --offline dist/B3D-M20-offline-b9b07bbf.zip --offline-sha256 033126bd9dc92c6b88e4f21ff2d0ae1f49e123c579a08af7d423b83c90c1cc55 --authoring dist/B3D-M19-lab-b9b07bbf.zip --authoring-sha256 db5fed7fb607c8c7d2f6c981ff60d39b6d00c77677e6e650526a76fdc570d1f5 --platform linux-x64 --destination "$HOME/lab-causeway"
```

## Headland 套件

兩端以這組 ZIP 各組裝出 193 份來源，快照摘要相同。組裝指令不編譯程式。[實編與網路串流驗收](M19_AUTHORING_HEADLAND.json)另有紀錄。此版網路來源唯讀。開發分支後續加入的十組模組研究功能需使用對應版本的編輯器及來源。

```powershell
python -B scripts/m20_authoring_setup.py --offline dist/B3D-M20-offline-9a535727.zip --offline-sha256 157402222a0e030fb090640109421cfd12b39cb3580245b6fcb90e91368dbe70 --authoring dist/B3D-M19-authoring-9a535727.zip --authoring-sha256 f91df17e0bbcaa3f05286e7e9f47f41640a643ac66aa2156dad64dfb29f88baf --platform windows-x64 --destination lab-headland
```

```bash
umask 077
python3 -B scripts/m20_authoring_setup.py --offline dist/B3D-M20-offline-9a535727.zip --offline-sha256 157402222a0e030fb090640109421cfd12b39cb3580245b6fcb90e91368dbe70 --authoring dist/B3D-M19-authoring-9a535727.zip --authoring-sha256 f91df17e0bbcaa3f05286e7e9f47f41640a643ac66aa2156dad64dfb29f88baf --platform linux-x64 --destination ~/lab-headland
```

## Seawall 套件

兩端均以[原封離線包和研究包](M20_LOCAL.sha256)組裝出 175 份研究來源。[原生實編及查驗](M19_AUTHORING_SEAWALL.json)使用同版編輯器。此版未包含開發分支後續新增的即時串流來源。

```powershell
python -B scripts/m20_authoring_setup.py --offline dist/B3D-M20-offline-489a94d4.zip --offline-sha256 0874f6c3edbeaca99827cbae2599a00b89147bb3da327a26a688f1293567f9b4 --authoring dist/B3D-M19-authoring-489a94d4.zip --authoring-sha256 d98a4f63e8b2bcc0194b6c60dc2a367f6fcadfdcf52f3ee91458abf96515617a --platform windows-x64 --destination lab
```

```bash
python3 -B scripts/m20_authoring_setup.py --offline dist/B3D-M20-offline-489a94d4.zip --offline-sha256 0874f6c3edbeaca99827cbae2599a00b89147bb3da327a26a688f1293567f9b4 --authoring dist/B3D-M19-authoring-489a94d4.zip --authoring-sha256 d98a4f63e8b2bcc0194b6c60dc2a367f6fcadfdcf52f3ee91458abf96515617a --platform linux-x64 --destination ./lab
```

## Harborlight 套件

本機 `B3D-M19-authoring-6206af89.zip` 對應的索引摘要為 `36a61ec369079b4786113e540f32a492d065f0f6548586fc347126d1424e1c9d`。兩平台都已從獨立來源套件組裝、核對原生入口、拒絕未授權建置，並在授權後各編譯記憶體核心基準及候選。Windows 編輯器缺少啟動腳本時會拒絕執行，沒有借用開發目錄的腳本。見[雙平台原始紀錄](M19_AUTHORING_HARBORLIGHT.json)。從倉庫根目錄執行以下指令，Windows 請使用 PowerShell。兩端均已用這兩份最終 ZIP 組裝 175 份來源，並以新程序讀回研究操作。

```powershell
python -B scripts/m20_authoring_setup.py --offline dist/B3D-M20-offline-6206af89.zip --offline-sha256 57e6952f572776cb1ed8a018ec0b099b3e29e3655a221537770a93ad02cfb8c4 --authoring dist/B3D-M19-authoring-6206af89.zip --authoring-sha256 9043460051c07edb535cb55a5560163597a3d79be37f3d7d788bc04ce7b1da0c --platform windows-x64 --destination lab
```

```bash
python3 -B scripts/m20_authoring_setup.py --offline dist/B3D-M20-offline-6206af89.zip --offline-sha256 57e6952f572776cb1ed8a018ec0b099b3e29e3655a221537770a93ad02cfb8c4 --authoring dist/B3D-M19-authoring-6206af89.zip --authoring-sha256 9043460051c07edb535cb55a5560163597a3d79be37f3d7d788bc04ce7b1da0c --platform linux-x64 --destination ./lab
```

## Foundry 套件

### Windows x64

```powershell
python -B scripts/m20_authoring_setup.py --offline dist/B3D-M20-offline-72725643.zip --offline-sha256 5be852f6061cb5144e428e5d63261b8bb0499837c8042a4b213831cea276b73e --authoring dist/B3D-M19-authoring-72725643.zip --authoring-sha256 c77ce9d62e95230ad9802209adfc46b3a219d6c735a1e3d238e1c2a11830902f --platform windows-x64 --destination lab
```

### Linux x64

在 Linux 原生檔案系統上執行，保留編輯器的執行權限。

```bash
python3 -B scripts/m20_authoring_setup.py --offline dist/B3D-M20-offline-72725643.zip --offline-sha256 5be852f6061cb5144e428e5d63261b8bb0499837c8042a4b213831cea276b73e --authoring dist/B3D-M19-authoring-72725643.zip --authoring-sha256 c77ce9d62e95230ad9802209adfc46b3a219d6c735a1e3d238e1c2a11830902f --platform linux-x64 --destination ./lab
```

成功時標準輸出只有一份 JSON。檢查 `success`、`result.release_id`、`result.location` 及 `result.sources`。核對工具、兩個封裝和原生程式來源後，可以在研究目錄讀取可用指令。

| 系統 | 在 lab 內執行 |
|---|---|
| Windows | `.\python\python.exe -B -s -E -X utf8 -m b3d schema game research source --json` |
| Linux | `python3 -B -s -E -X utf8 -m b3d schema game research source --json` |

## 已驗證的行為

Windows 與 WSL2 Ubuntu 各自從兩份 Foundry ZIP 組裝，取得 175 份研究來源。另啟程序可讀回 `game.research.source`。Windows 重複指定相同目錄回覆 `DESTINATION_EXISTS`。將 Breakwater 的離線包與 Foundry 的來源包配對時，兩個 ZIP 的個別摘要皆正確，組裝仍回覆 `DELIVERY_VERSION_MISMATCH` 且未建立目標。

驗證階段拒絕不符的索引、版本或編輯器摘要。若寫入階段發生磁碟錯誤，工具保留部分目錄，不會接管既有資料。原生修改及編譯另按[研究流程](M19_SOURCE.md)執行。
