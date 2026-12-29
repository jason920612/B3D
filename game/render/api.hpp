#pragma once
#include "../src/api.hpp"
#include <memory>
#include <vector>
#include <array>
namespace b3d::render {
struct Vertex { float position[3], normal[3], uv[2]; };
struct Instance { float model[16], normal[16], color[4]; uint32_t id, texture, no_sun_cast, pad; };
struct Draw { uint32_t first_index,index_count,first_instance,instance_count; };
struct Constants {
    float vp[16], forward[4], light[4]; // row-major; light.w preview=1
    float lampPosition[4][4]{}, lampIntensity[4][4]{}; // 相機相對座標、公尺；單位 Y 正規化後的 RGB cd
};
struct Scene {
    std::vector<Vertex> vertices;
    std::vector<uint32_t> indices;
    std::vector<Instance> instances;
    std::vector<Draw> draws;
    uint32_t texture_size=1, texture_count=1;
    std::vector<uint8_t> rgba; // sRGB Texture2DArray
    Constants constants{};
    J camera, mapping;
    std::string asset_digest;
#if defined(_WIN32) && defined(B3D_RENDER) && defined(B3D_HAS_ANIMATION)
    std::vector<std::array<float,4>> skin_rows; // M13 bind space + sampled bone transforms
#endif
};
struct Frame {
    std::string scene_linear, depth_m, normal_world, instance_id; // tight raw bytes
    J metrics=J::object();
    std::string display_rgba; // sRGB RGBA8，背景 alpha=0，供玩家合成天空與 HUD
#if defined(_WIN32) && defined(B3D_RENDER) && defined(B3D_HAS_ANIMATION)
    std::vector<std::array<float,3>> skin_positions;
#endif
};
struct Config {
    std::string adapter_id;
    uint64_t generation=1;
    void* hwnd=nullptr;
    bool debug=false, vsync=true;
    Path shader_dir;
    bool display_only=false; // 玩家只需顯示附件，擷取維持原始感知平面
    bool sun_dxr=false; // 僅玩家明確請求的 D3D12 直接日光陰影
};
struct Device {
    virtual ~Device()=default;
    virtual J info() const=0;
    virtual Frame draw(const Scene&,uint32_t width,uint32_t height,bool readback)=0;
};
using GPU = std::unique_ptr<Device>;
// probe returns array of adapters, each {adapter_id,available,name,...}; throw Error on loader failure
J probe_vulkan();
J probe_d3d12();
GPU make_vulkan(const Config&);
GPU make_d3d12(const Config&);
Scene make_scene(const J& state,const J& view,uint32_t width,uint32_t height,const std::string& shading);
J shader_build(const Path& root,const J& request);
J window_op(const Path& root,const J& request);
J capture(const Path& root,const J& request);
J inspect_capture(const Path& root,const J& request);
J publish(const Path& root,const std::string& id,const Scene& scene,const Frame& frame,
          uint32_t width,uint32_t height,const J& planes,const J& metadata);
J graph(uint32_t width,uint32_t height,bool readback,bool present);
J probe(const J& parameters);
GPU open_device(const std::string& backend,const Config& config);
J pinned(const Path& root,const J& view);
J operation(const Path& root,const J& request);
}
