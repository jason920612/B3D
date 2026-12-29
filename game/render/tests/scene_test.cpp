#include "../scene.hpp"
#include <cassert>
#include <cmath>

using namespace b3d;
using namespace b3d::render;

int main() {
    J state={{"counter",0}};
    auto load=[&](std::string id,unsigned width=256,unsigned height=256) {
        J view={{"world_id","w"},{"instance_id","session"},{"camera_id",id}};
        return make_scene(state,view,width,height,"preview");
    };
    auto quad=load("quad");
    assert(quad.mapping.size()==4 && quad.instances.size()==3);
    assert(quad.instances[1].model[0]<0 && quad.instances[1].normal[0]<0);
    assert(quad.instances[2].id==3 && quad.instances[2].model[11]==-8);
    assert(quad.constants.vp[11]-8*quad.constants.vp[10]==0);
    assert(quad.constants.vp[11]-quad.constants.vp[10]==1);
    auto casters=make_scene(state,{{"world_id","w"},{"instance_id","session"},{"camera_id","quad"},
                                   {"include_casters",true}},256,256,"unlit");
    assert(casters.instances.size()==4 && casters.mapping==quad.mapping);
    assert(casters.asset_digest==quad.asset_digest && casters.constants.light[3]==0);

    for (auto id : {"ray8","ray9","ortho"}) {
        bool odd=std::string_view(id)=="ray9";
        auto side=odd?9u:8u;
        auto s=load(id,side,side);
        auto vp=s.constants.vp;
        assert(s.instances.at(0).model[11]==-4 && s.vertices[0].normal[2]==1);
        double w=vp[15]-4*vp[14];
        double x=(2*(odd?7.5:6.5)/side-1)*w/vp[0];
        double y=(1-2*(odd?4.5:5.5)/side)*w/vp[5];
        assert(std::abs(x-(odd?3.:2.5))<1e-6 && std::abs(y-(odd?0.:-1.5))<1e-6);
    }
    auto grid=load("grid",1920,1080);
    assert(grid.instances.size()==1024 && grid.draws.size()==1 && grid.draws[0].instance_count==1024);
    assert(grid.rgba.size()==512*512*16*4);
    auto start=grid.constants.vp[1];
    grid_frame(grid,3);
    assert(grid.constants.vp[1]!=start && grid.constants.light[3]==1);
    for (const auto& obj:grid.instances)
        assert(in_frustum(grid,obj,{-.5,-.5,-.5},{.5,.5,.5}));

    auto island=load("main");
    auto harbor=load("harbor");
    assert(island.asset_digest==harbor.asset_digest && island.mapping==harbor.mapping);
    assert(island.mapping.size()>=10 && island.instances.size()==island.mapping.size());
    assert(island.constants.forward[0]!=harbor.constants.forward[0]);
    state["counter"]=1;
    auto rotated=load("main");
    assert(rotated.asset_digest==island.asset_digest);
    assert(rotated.instances.front().model[1]!=island.instances.front().model[1]);
    try { load("unknown"); assert(false); }
    catch (const Error& e) { assert(e.code=="NOT_FOUND"); }
    CameraSpec invalid;
    invalid.forward=invalid.up;
    try { setup_camera(quad,invalid); assert(false); }
    catch (const Error& e) { assert(e.code=="INVALID_ARGUMENT"); }
}
