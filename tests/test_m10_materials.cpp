#include "play/raster.hpp"
#ifdef TEST_PLAYER_GPU
#include "render/player.hpp"
#endif
#include <cassert>
#include <iostream>
using namespace b3d;

// Two instances share the same quad and bind opposite material palettes.
// Their triangles share vertices. Both slot selection and instance identity matter.
int main(int argc,char** argv) {
    const std::string backend=argc==2?argv[1]:"software";
    auto world=J::parse(R"({
        "camera":{"origin_m":[0,0,0],"forward":[1,0,0],"up":[0,0,1],"fov_y_rad":0.9272952},
        "materials":{"red":{"base_color":[1,0,0,1]},"green":{"base_color":[0,1,0,1]}},
        "meshes":{"quad":{"positions":[[2,0.8,-0.6],[2,-0.8,-0.6],[2,-0.8,0.6],[2,0.8,0.6]],
                          "indices":[0,1,2,0,2,3],"slots":[0,1]}},
        "nodes":{
            "left":{"mesh":"quad","materials":["red","green"],"matrix":[1,0,0,0,0,1,0,0.89,0,0,1,0,0,0,0,1]},
            "right":{"mesh":"quad","materials":["green","red"],"matrix":[1,0,0,0,0,1,0,-0.89,0,0,1,0,0,0,0,1]}
        }
    })");
    constexpr int width=320,height=180;
    std::vector<uint32_t> pixels(width*height);
#ifdef TEST_PLAYER_GPU
    std::unique_ptr<render::PlayerGPU> gpu;
    if(backend!="software")gpu=std::make_unique<render::PlayerGPU>(backend,exe_path().parent_path()/"shaders");
#else
    if(backend!="software")return 2;
#endif
    auto draw=[&] {
#ifdef TEST_PLAYER_GPU
        if(gpu){gpu->draw(pixels.data(),width,height,world,J::object());return;}
#endif
        play::raster(pixels.data(),width,height,world,J::object());
    };
    auto red=[&](int x,int y) {
        auto pixel=pixels.at(y*width+x);
        int r=(pixel>>16)&255,g=(pixel>>8)&255;
        assert(std::abs(r-g)>100);
        return r>g;
    };
    draw();
    assert(red(80,115)&&!red(80,65)&&!red(240,115)&&red(240,65));
    std::swap(world["nodes"]["left"]["materials"],world["nodes"]["right"]["materials"]);
    draw();
    assert(!red(80,115)&&red(80,65)&&red(240,115)&&!red(240,65));
    auto& mesh=world.at("meshes").at("quad");
    mesh.erase("slots");
    draw();
    assert(!red(80,115)&&!red(80,65)&&red(240,115)&&red(240,65));
    for(auto bad:{J::array({0}),J::array({-1,0}),J::array({0,2}),J::array({0,1.5})}) {
        mesh["slots"]=bad;
        bool rejected=false;
        try{draw();}catch(const Error& error){rejected=error.code=="INVALID_ARGUMENT";}
        assert(rejected);
    }
    mesh["slots"]={1,0};
    draw();
    assert(red(80,115)&&!red(80,65)&&!red(240,115)&&red(240,65));
    std::cout<<J{{"backend",backend},{"instances",2},{"invalid_cases",4},{"recovered",true}}.dump()<<'\n';
}
