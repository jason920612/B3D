#pragma once
#include "api.hpp"

namespace b3d::render {
// grid 的固定路徑只更新相機，幾何與紋理可沿用原裝置快取。
void grid_frame(Scene& scene, double seconds);

struct CameraSpec {
    double aspect=1;
    std::array<double,3> eye{0,0,8}, forward{0,0,-1}, up{0,1,0}, light{-.2,-.66,.9};
    double near_m=.1, far_m=1000, height_m=8, fov_y_rad=0; // 0 為正交
};
// 更新 camera, constants，保留 light.w，呼叫端另填 camera_id。
void setup_camera(Scene& scene, const CameraSpec& camera);
bool in_frustum(const Scene& scene, const Instance& obj, std::array<double,3> low, std::array<double,3> high);
void digest_assets(Scene& scene);
Scene assets_scene(const J& asset, const J& view, uint32_t width, uint32_t height,
                   const std::string& shading, bool allow_degraded);
}
