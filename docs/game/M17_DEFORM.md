# M17 帆布、邊掃掠與護舷

本頁覆蓋 [M17-P02](M17.md) 的 A03、A04。這些系統採 SI 單位、世界座標和 CPU 雙精度，在每個固定 tick 內做指定次數的子步。所有載荷由 `game.effects.trigger` 排程。`game.effects.inspect` 可依 `system_id` 和 `tick` 取得歷史結果。

## 設定與操控

以下為 `game.effects.configure` 的 `parameters` 範例。

```json
{
  "tick": 0,
  "wind": [0, 0, 0],
  "systems": [
    {"type":"cloth","system_id":"sail","gap":0.022,"thickness":0.02,"anchors":[0,2]},
    {"type":"soft","system_id":"fender","side":1,"density":30,"stiffness":1000,"damping":100},
    {"type":"ccd","system_id":"edge","edge_a":[[-1,0,0],[1,0,0]],"edge_b":[[0,-1,1],[0,1,1]],"motion":[0,0,-2],"thickness":0.02}
  ]
}
```

範例中兩個錨點於半秒內向外移動各 0.1 m。確定受力後在第 31 步釋放兩錨。若要手工指定骨架位置，可將每個 tick 的合成後位置分別排入 `targets`，並設 `duration` 為 1。尚無自動骨架訂閱。

```json
{"system_id":"sail","entity_id":"sail","tick":1,"source":"deck","sequence":1,"kind":"load","payload":{"targets":[{"index":0,"position":[-0.6,0,0.5]},{"index":2,"position":[0.6,0,0.5]}],"duration":30}}
```

```json
{"system_id":"sail","entity_id":"sail","tick":31,"source":"deck","sequence":2,"kind":"release","payload":{"anchors":[0,2]}}
```

| 系統 | 參數及可觀察結果 |
|---|---|
| cloth | `origin` 為 XZ 平面的矩形中心。`rows`、`cols` 預設各 3，範圍 2–32，按左上至右下逐列編號。`width`、`height` 預設各 1 m，面密度 `areal_density` 預設 1 kg/m²。預設固定上方兩角。 |
| cloth | `stretch`、`shear`、`bend` 分別約束鄰點、對角、隔點距離。彎曲採隔點近似。`seams` 可增設 `{"a":0,"b":4,"stiffness":100}` 這類以靜止距離接合的縫線。風加速度為 `wind_gain × wind`，速度阻尼率 `damping` 採 s⁻¹。 |
| cloth | `load` 也可給 `{"point":[0,0,0],"force":[0,2,0],"duration":30}`，向最近自由點施力。兩平板分設於中心 Y 座標兩側，`gap` 是兩板之間淨寬，未設定時為 10⁶ m。可在載荷同時改變間隙。夾縫過窄或錨點越界回 `EXECUTION_FAILED`，回報錨點及超出距離。 |
| soft | `origin` 為底面中心，`side` 為邊長。`load` 給 `{"height":0.8,"duration":120}` 會在 120 步內壓至 0.8 m 後持續定位，`release` 給 `{}` 卸載。也可給 `{"point":[0,0,1],"force":[0,0,-200],"duration":60}`，僅支援頂面中心的 Z 向力。新驅動會取代原驅動。 |
| soft | 讀取 `height`、`width`、`load_force` 得到曲線。`vertices` 和 `tetrahedra` 以頂點位元 0、1、2 代表 X、Y、Z 高側。檢查六個有號體積及 `volume`，遇倒置、退化或偏離適用高度範圍會中止。 |
| ccd | 固定線段 A，線段 B 平移 `motion`，`thickness` 為合計接觸厚度。距離沿直線呈凸函數，先找最小點再對兩側分別二分。回傳 `minimum_distance` 及首末接觸比例 `contact_interval`。分離時為 null。接近擦碰且無法確認命中時會回報未解。 |

### 求解與計量

帆布與護舷預設 `solver=xpbd`、`substeps=8`，可改 `force` 作為顯式彈簧力參考。帆布 XPBD 每子步重置乘子，預設 `iterations=4`，柔順項為 1/(剛度 × 子步秒數²)。每次投影後重查兩平板，接觸時移除朝向板面的法向速度。錨點採外部指定的無慣性支座，先移動錨點並計算其對彈簧所做的功，再積分自由節點。解除時以零初速轉為自由點。

護舷採單一軸向模態，底面中心固定、兩側自由橫展，等體積條件給出寬度為邊長乘以「邊長／高度」的平方根。以線性軸向速度場推得有效質量為總質量的三分之一，忽略橫向慣性。預設彈簧阻尼方程以隱式歐拉直接解出單約束結果。這個立方體案例可測恢復與翻轉，體積由模型直接約束，無法據此推論任意四面體網格的收斂能力。

逐步保存 `elastic_energy`、`kinetic_energy`、`dissipation` 和 `energy_residual`。帆布另存 `anchor_work`、`external_work`、`contact_loss`、`correction`、`multipliers`、`max_stretch` 與子步峰速 `peak_speed`。殘差採能量變化減外功再加已建模耗散，負值表示尚有數值損失。校正量為各節點逐次沿板法向調整距離的總和，單位為 m。

### 能力邊界

邊對邊僅支援固定姿態的線性平移查詢。帆布僅處理頂點對平行 Y 法向平板，包含有限厚度。任意三角面掃掠、變形邊的連續自碰撞、任意非結構網格、雙向動態剛體均未驗收。`self_collision=true`、非單向 `coupling` 與替代護舷拓撲會被拒絕。護舷不計重力、塑性或非中心載荷。旗布可與髮絲共用風樣本，不會接收裝飾系統反作用。

## 重現 A03、A04

在專案根目錄用含 effects 的原生執行檔執行。每次驗收保留新目錄，含逐幀資料、輸入和建置摘要。

```powershell
python scripts/m17_accept.py --exe .runtime/game/build/b3d-game.exe --only deform
```

首次獨立 C++23 求解器測試以 1/60 s 步進，尚未涵蓋遊戲視窗或 Blender。正、反序邊掃掠接觸區間均為 [0.49, 0.51]。另將第二條線段移至 x=1.021 m，最小距離 0.021 m，未誤報接觸。厚 0.02 m 的帆布在 0.022 m 夾縫中拉緊，另向中心施加 2 N 側力，0.019 m 夾縫拒收。

| 模型與每步子步數 | 釋放後峰速 m/s | 錨功 J | 釋放前儲能 J | 90 步累積殘差 J |
|---|---:|---:|---:|---:|
| XPBD 8 | 2.50993 | 0.87684 | 0.87442 | −0.38399 |
| XPBD 16 | 2.56378 | 0.87672 | 0.87442 | −0.24088 |
| force 8 | 2.61724 | 0.87643 | 0.87442 | 0.00058 |
| force 16 | 2.61784 | 0.87651 | 0.87442 | −0.00039 |

兩者半步重算峰速差各為 2.10% 和 0.023%。XPBD 數值耗散仍明顯，不宜用此配置估計可回收的碰撞能。

護舷於 2 s 壓至 0.8 m，卸載後再觀察 10 s。上述四組設定均回到 1 m，最小有號體積約 0.166667 m³，整體體積最大誤差 3.34 × 10⁻¹⁶ m³ 以內。依表列組別順序，累積阻尼耗散分別約 21.622、21.833、22.032、22.040 J。零體積及反向繞序均拒收。完整曲線由 `scripts/m17_deform.py` 的 `force_displacement` 和逐幀資料提供。
