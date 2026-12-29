#include "../scene.hpp"
#include <cassert>

using namespace b3d;
using namespace b3d::render;

int main() {
    auto asset=J::parse(R"({
      "nodes":{"parent":{"matrix":[1,0,0,0,0,1,0,0,0,0,1,-4,0,0,0,1]},
               "a":{"parent":"parent","mesh":"tri","materials":["red"],
                    "matrix":[-2,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]},
               "b":{"mesh":"tri","matrix":[1,0,0,0,0,1,0,0,0,0,1,50,0,0,0,1]}},
      "meshes":{"tri":{"positions":[[0,0,0],[1,0,0],[0,1,0]],"indices":[0,1,2],"uv":[[0,0],[1,0],[0,1]]}},
      "materials":{"red":{"texture":"test","base_color":[1,0,0,1]}},
      "textures":{"test":{"mime":"image/bmp","data":"Qk0+AAAAAAAAADYAAAAoAAAAAgAAAAEAAAABABgAAAAAAAgAAAAAAAAAAAAAAAAAAAAAAAAAAAD//wAAAAA="}},
      "camera":{"origin_m":[0,0,0],"forward":[0,0,-1],"up":[0,1,0],"near_m":1,"far_m":8,"height_m":8}
    })");
    J view={{"world_id","w"},{"instance_id","i"},{"camera_id","main"}};
    auto load=[&](bool degraded=false) { return assets_scene(asset,view,128,128,"unlit",degraded); };
    auto s=load();
    assert(s.mapping.size()==2 && s.instances.size()==1 && s.draws.size()==1);
    assert(s.instances[0].normal[0]==-.5f && s.instances[0].model[11]==-4);
    assert(s.vertices[0].normal[2]==1 && s.vertices[0].uv[1]==1 && s.indices[1]==2);
    assert(s.texture_size==4 && s.instances[0].normal[3]==.5f && s.instances[0].normal[7]==.25f);
    assert(s.rgba[64]==255 && s.rgba[70]==255 && s.rgba[72]==255 && s.rgba[78]==255);
    view["include_casters"]=true;
    assert(load().instances.size()==2);
    asset["materials"]["red"]["roughness"]=.1;
    try { load(); assert(false); } catch(const Error& e) { assert(e.code=="CAPABILITY_UNAVAILABLE"); }
    assert(load(true).camera.at("degraded").size()==1);
    asset["nodes"]["parent"]["parent"]="a";
    try { load(true); assert(false); } catch(const Error& e) { assert(e.code=="INVALID_ARGUMENT"); }
}
