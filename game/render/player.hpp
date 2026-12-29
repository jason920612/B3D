#pragma once
#include "api.hpp"
#include <map>

namespace b3d::render {
class PlayerGPU {
    GPU device;
    Scene scene;
    J meshes;
    std::map<std::string,std::map<size_t,Draw>> spans;
    uint64_t revision=0;
    void load_meshes(const J& source);
public:
    PlayerGPU(const std::string& backend,const Path& shader_dir,const std::string& adapter_id={},bool sun_dxr=false);
    void draw(uint32_t* pixels,int width,int height,const J& world,const J& session);
    J info() const { return device->info(); }
};
}
