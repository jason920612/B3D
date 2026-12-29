#include "skin.hpp"
#include "render/scene.hpp"
#include "render/publish.hpp"
#include "render/window.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <map>

namespace b3d::animation {
namespace {
using Vec = std::array<double,3>;
using Row = std::array<float,4>;
using RGB = std::array<uint8_t,3>;
constexpr unsigned width=512;

float finite_float(double value) {
    if (!std::isfinite(value) || std::abs(value)>1e18)
        throw Error("INVALID_ARGUMENT","Animation value outside graphics range");
    return static_cast<float>(value);
}
Row row(const Vec& v,float w) {
    return {finite_float(v[0]),finite_float(v[1]),finite_float(v[2]),w};
}
uint8_t encode(double c) {
    if (!(c>=0 && c<=1)) throw Error("INVALID_ARGUMENT","Invalid vertex color");
    return static_cast<uint8_t>(std::lround(255*(c<=.0031308?12.92*c:1.055*std::pow(c,1./2.4)-.055)));
}

// Bind-space geometry alone sets the view. Neither posing nor camera placement
// reads the CPU reference vertices used for the independent comparison below.
render::Scene scene_for(const J& skeleton,const J& pose) {
    render::Scene s;
    if (!skeleton.contains("indices") || !skeleton.contains("vertices"))
        throw Error("INVALID_ARGUMENT","M7 skin display needs vertices and triangle indices");
    const auto& vertices=skeleton.at("vertices");
    const auto& indices=skeleton.at("indices");
    if (vertices.empty() || indices.empty() || indices.size()%3)
        throw Error("INVALID_ARGUMENT","Empty or incomplete triangle mesh");
    if (vertices.size()>1000000 || indices.size()>6000000)
        throw Error("RESOURCE_EXHAUSTED","Animation mesh exceeds the display budget");
    s.indices.reserve(indices.size());
    for (const auto& i:indices) {
        if (!i.is_number_integer() || i<0 || i>=vertices.size())
            throw Error("INVALID_ARGUMENT","Invalid skin triangle index");
        s.indices.push_back(i.get<uint32_t>());
    }
    s.vertices.resize(vertices.size());
    auto& rows=s.skin_rows;
    rows.resize(1+3*vertices.size());
    rows[0][0]=float(vertices.size());
    std::map<RGB,size_t> palette;
    s.texture_size=8;
    s.rgba.resize(8*8*4,255);
    Vec low{},high{};
    for (size_t i=0;i<vertices.size();++i) {
        const auto& v=vertices.at(i);
        const auto& joints=v.at("joints");
        const auto morphs=v.value("morphs",J::object());
        if (rows.size()+morphs.size()+5*joints.size()>8000000)
            throw Error("RESOURCE_EXHAUSTED","Animation input exceeds GPU storage budget");
        const auto pos=v.at("position").get<Vec>();
        const auto normal=v.value("normal",Vec{0,-1,0});
        const auto color=v.value("color",Vec{.12,.58,.76});
        RGB rgb{encode(color[0]),encode(color[1]),encode(color[2])};
        const auto entry=palette.try_emplace(rgb,palette.size()).first->second;
        if (entry>=64) throw Error("RESOURCE_EXHAUSTED","Animation preview requires at most 64 palette colors");
        for (int j=0;j<3;++j) {
            s.rgba[entry*4+j]=rgb[j];
            low[j]=i?std::min(low[j],pos[j]):pos[j];
            high[j]=i?std::max(high[j],pos[j]):pos[j];
            s.vertices[i].position[j]=finite_float(pos[j]);
            s.vertices[i].normal[j]=finite_float(normal[j]);
        }
        rows[1+3*i]=row(pos,(float(entry%8)+.5f)/8);
        rows[2+3*i]=row(normal,(float(entry/8)+.5f)/8);
        rows[3+3*i]={float(rows.size()),float(morphs.size()),float(joints.size()),0};
        for (const auto& [id,delta]:morphs.items())
            rows.push_back(row(delta.get<Vec>(),finite_float(pose.at("curves").value(id,0.))));
        for (size_t j=0;j<joints.size();++j) {
            const auto& id=joints.at(j).get_ref<const std::string&>();
            const auto& bone=pose.at("bones").at(id);
            const auto& matrix=skeleton.at("inverse_binds").at(id);
            for (size_t k=0;k<12;k+=4)
                rows.push_back({finite_float(matrix[k]),finite_float(matrix[k+1]),
                                finite_float(matrix[k+2]),finite_float(matrix[k+3])});
            rows.push_back(bone.at("rotation").get<Row>());
            rows.push_back(row(bone.at("translation").get<Vec>(),v.at("weights").at(j).get<float>()));
        }
    }
    for (size_t i=0;i<s.indices.size();i+=3) {
        auto same=[&](size_t j) {
            return rows[1+3*s.indices[i]][3]==rows[1+3*s.indices[j]][3] &&
                   rows[2+3*s.indices[i]][3]==rows[2+3*s.indices[j]][3];
        };
        if (!same(i+1) || !same(i+2))
            throw Error("INVALID_ARGUMENT","Use one preview color per triangle");
    }
    render::CameraSpec camera;
    double extent=std::max({.1,high[0]-low[0],high[1]-low[1],high[2]-low[2]});
    for (int j=0;j<3;++j) camera.eye[j]=(high[j]+low[j])*.5;
    camera.eye[1]-=extent*3;
    camera.height_m=extent*1.5;
    camera.far_m=extent*8;
    camera.forward={0,1,0};
    camera.up={0,0,1};
    camera.light={-.42,-.8,.55};
    render::setup_camera(s,camera);
    s.constants.light[3]=1;
    render::Instance instance{};
    for (int j=0;j<4;++j) {
        instance.model[5*j]=instance.normal[5*j]=1;
        instance.color[j]=1;
        if (j<3) instance.model[4*j+3]=finite_float(-camera.eye[j]);
    }
    instance.id=1;
    s.instances.push_back(instance);
    s.draws.push_back({0,uint32_t(s.indices.size()),0,1});
    return s;
}
}

J draw_skin(const Path& root,const J& compiled,const J& pose,const std::string& backend,bool debug,
            bool sun_dxr,const J* previous) {
    auto scene=scene_for(compiled.at("skeleton"),pose);
    render::Scene before;
    if(sun_dxr) {
        render::digest_assets(scene);
        if(previous) {
            before=scene_for(compiled.at("skeleton"),*previous);
            render::digest_assets(before);
        }
    }
    auto frame=render::present_pose(root,scene,backend,debug,width,sun_dxr,previous?&before:nullptr);
    const auto& reference=pose.at("vertices");
    if (frame.skin_positions.size()!=reference.size() || reference.empty())
        throw Error("EXECUTION_FAILED","Skin readback count mismatch");
    double maximum=0;
    for (size_t i=0;i<reference.size();++i) {
        const auto a=reference.at(i).get<Vec>();
        const auto& b=frame.skin_positions[i];
        double e=std::hypot(a[0]-b[0],a[1]-b[1],a[2]-b[2]);
        if (!std::isfinite(e)) throw Error("EXECUTION_FAILED","Nonfinite GPU skin position");
        maximum=std::max(maximum,e);
    }
    const auto folder=root/"animation"/"images";
    std::filesystem::create_directories(folder);
    const auto image=std::filesystem::absolute(folder/(uuid()+".png"));
    const auto temporary=folder/(uuid()+".tmp");
    try {
        render::write_display_png(temporary,frame,width,width);
        std::filesystem::rename(temporary,image);
    } catch (...) {
        std::error_code ignored;
        std::filesystem::remove(temporary,ignored);
        throw;
    }
    const auto& device=frame.metrics.at("device");
    const auto path=image.u8string();
    return {{"backend",backend},{"hardware",!device.value("software",false) && !device.value("software_adapter",false)},
            {"vertices",frame.skin_positions},{"vertex_count",reference.size()},{"max_error_m",maximum},
            {"metrics",frame.metrics},{"camera",scene.camera},{"image_sha256",sha256(read_file(image))},
            {"image_path",std::string(path.begin(),path.end())}};
}
}
