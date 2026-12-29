# M8 資產介面

共同形狀為 Python dict，含 nodes、meshes、materials、textures 四個 dict，個別鍵為字串永久 ID。可另含 dependencies (list of dict)、losses (list)、metadata (dict)。
- nodes[id] = {"name":str, "parent":id or None, "matrix":[16 個 row major 局部 4x4 數值，平移索引 3/7/11], "mesh":id or None, "materials":[id], "visible":bool, "source":dict, "components":dict}。可選 camera/light。單位公尺 Z 向上。
- meshes[id] = {"positions":[[x,y,z],...],"indices":[i,j,k,...],"normals":[[x,y,z],...],"uv":[[u,v],...],"slots":[每三角形一個材質槽整數]}，法線和 UV 可空，slots 可略。鏡射留 matrix。
- materials[id] = {"base_color":[r,g,b,a],"texture":id or None,"metallic":number,"roughness":number}
- textures[id] = {"mime":str,"data":base64str}
- glTF 的 `KHR_lights_punctual` 未指定範圍的點光源匯入為 `nodes[id].light = {"type":"POINT","kind":"point","unit":"cd","intensity":120,"color":[1,0.5,0.1]}`。位置沿用節點矩陣。必要擴充中不支援的光型或範圍會回報 `CAPABILITY_UNAVAILABLE`，選用擴充依損失策略記錄。glTF 匯出尚未支援燈具。未指定光效與配光時不將 Blender 的瓦特值當成燭光。
- b3d.m8_exchange 和 b3d.m8_blend 都提供 import_asset(path: Path, params: dict) -> 上述 dict 和 export_asset(asset:dict, path:Path, params:dict) -> dict 報告。params 包含 format (blend/gltf/glb/usd/usda/usdc)、dependency_root (絕對字串)、scene、frame、blender (可略)、pairing 等。錯誤 raise b3d.B3DError。
- b3d.m8_blend.apply_edits(path:Path, destination:Path, changes:list, params:dict) -> 新資產 dict，changes 每筆 {entity_id,field,value}。支援欄位見 [同步協議](../../docs/game/M08_SYNC.md)。
- b3d.m8_sync.execute(root:Path, request:dict) -> result dict，root 為 workspace，按目標比對基準及冪等鍵。場景固定依 b3d.m8_store.head(folder:Path, asset_id:str) -> digest str 或 None，b3d.m8_store.read(folder, asset_id, revision) -> {"asset":dict,"path":str,"params":dict,"asset_id":str,"revision":str,"source_map":dict}，b3d.m8_store.publish(folder,asset_id,asset,path,params,base_revision) -> 同 read，檢查基準。folder = b3d.game.data_root(root,branch)/"assets"。scene_id 即 asset_id。source_map[entity_id] = {source, fields:{field:{write,field,...}}}。

## 原生入口

[loader.hpp](loader.hpp) 的 `b3d::assets::load(root, manifest_digest)` 使用分支根目錄，回傳上述四組字典，另有 `world_id`、`manifest_digest`、`sources` 和 `proxies`。編輯用的來源欄位只存放於創作端。多來源的物件、材質和網格鍵帶有 `asset_id::` 前綴。完整路線見 [編譯與攜出](../../docs/game/M08_START.md)。

`latest(root,world_id)` 讀取最後發布的摘要，已開始的遊戲應持有啟動時鎖定的摘要。`compatible(previous,next)` 檢查同一世界的節點集合、變換、網格、元件和碰撞代理是否一致，僅允許顯示、燈光和材質差異直接換版。
