# M14-A05　Linux 選速策略建置及驗收

這一輪只在同機 Ubuntu 26.04 WSL2 x86-64 建置 NPC、物理與無頭宿主，未使用圖形裝置或變更 Inlet 封裝。實測 GNU C++ 15.2、CMake 4.2.3、Ninja 1.13.2、OpenSSL 3.5.5、Python 3.14.4。選速介面、修改後重連結方式和回退限制詳見[策略切換說明](M14_SWAP.md)。

## 重現

從倉庫根目錄執行。此次使用本機獨立來源副本及兩個新建置目錄，採用 `-O1` 縮短編譯時間。請只對受信任的原生實作執行。

```bash
set -eu
root="$(mktemp -d)"
mkdir "$root/game" "$root/tests"
cp -r game/{src,plugins,linux,physics,npc,play,cmake,vendor,tests,modules.cmake} "$root/game/"
cp tests/test_m14*.cpp "$root/tests/"
for mode in ON OFF; do
    cmake -S "$root/game/linux" -B "$root/$mode" -G Ninja \
        -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS_RELEASE="-O1 -DNDEBUG" \
        -DB3D_MODULES=ON -DB3D_MODULE_LIST=npc,physics -DB3D_NPC_CLEARANCE="$mode"
    targets=(b3d-game)
    if [ "$mode" = ON ]; then targets+=(m14_steer_test); fi
    cmake --build "$root/$mode" --target "${targets[@]}" -j6
done
python3 -B scripts/check_m14_swap.py --build "$root/ON" --without-policy "$root/OFF" \
    --output "$root/swap.json"
```

## 觀測

[Linux 驗收紀錄](M14_SWAP_LINUX.json)與[Windows 紀錄](M14_SWAP.json)使用相同的策略來源和介面。Linux 在車輛旁改選 (3.602, −1.740, 0) m/s。六名守衛的單工作者和四工作者實例於第 5 步換版，全部 12 步一致。從第 4 步快照重播後續 8 步與內建對照組相同。關閉選配的另一份建置拒絕帶有候選鎖的實例，空實例也保留鎖。

三種策略各有 40 人通過，封路 400 步，其中 65 步在橋上的持有者已逾期。兩平台均於第 7,200 步完成，通行順序及准入和離橋時間的摘要一致。重跑 Linux 的 7,199 行掃掠紀錄，逐份驗證原始摘要並將 LF 換成 CRLF，三份都與 Windows 原始紀錄相符。僅針對這個橋面案例。外部策略版本鎖包含平台及靜態庫摘要，兩端外部策略狀態摘要不同，不可跨建置移植此鎖。

可在同次組裝後如此複核掃掠紀錄，保留原檔。

```bash
"$root/ON/m14_steer_test" "$root/bridge" > "$root/results.json"
python3 -B - "$root" <<'PY'
from hashlib import sha256
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
win = json.loads(Path("docs/game/M14_SWAP.json").read_text())["bridge"]
linux = json.loads((root / "swap.json").read_text())["bridge"]
for a, b in zip(win, linux, strict=True):
    assert a["module"] == b["module"] and a["grants_sha256"] == b["grants_sha256"]
    data = (root / ("bridge." + a["module"] + ".jsonl")).read_bytes()
    assert sha256(data).hexdigest() == b["trace_sha256"]
    assert sha256(data.replace(b"\n", b"\r\n")).hexdigest() == a["trace_sha256"]
PY
```
