#include "player.hpp"
#include "preview_lights.hpp"
#include "../play/view.hpp"

namespace b3d::render {
using namespace play::view;

PlayerGPU::PlayerGPU(const std::string& backend,const Path& shader_dir,const std::string& adapter_id,bool sun_dxr) {
    Config config;
    config.shader_dir=shader_dir;
    config.adapter_id=adapter_id;
    config.display_only=true;
    if(sun_dxr && backend!="d3d12")
        throw Error("CAPABILITY_UNAVAILABLE","Sun shadows require D3D12 DXR 1.1");
    config.sun_dxr=sun_dxr;
    if(backend=="vulkan") device=make_vulkan(config);
#ifdef _WIN32
    else if(backend=="d3d12") device=make_d3d12(config);
#endif
    else throw Error("CAPABILITY_UNAVAILABLE","Unsupported player GPU backend",{{"backend",backend}});
}

void PlayerGPU::load_meshes(const J& source) {
    if(meshes==source) return;
    meshes=nullptr;
    spans.clear();
    scene=Scene{};
    scene.rgba={255,255,255,255};
    for(const auto& [key,m]:source.items()) {
        const auto& indices=m.at("indices");
        const auto& points=m.at("positions");
        if(indices.size()%3 || indices.size()>UINT32_MAX-scene.indices.size())
            throw Error("INVALID_ARGUMENT","Invalid player triangle count",{{"mesh",key}});
        auto& ranges=spans[key];
        for(const auto& [slot,faces]:material_faces(m,key)) {
            ranges[slot]={uint32_t(scene.indices.size()),uint32_t(faces.size()*3),0,0};
            for(size_t i:faces) {
                auto point=[&](size_t j){return xyz(points.at(indices.at(i+j).get<size_t>()));};
                Vec a=point(0),b=point(1),c=point(2);
                Vec n=normalized(cross3(b-a,c-a));
                for(Vec p:{a,b,c}) {
                    scene.indices.push_back(uint32_t(scene.vertices.size()));
                    scene.vertices.push_back({{p.x,p.y,p.z},{n.x,n.y,n.z},{}});
                }
            }
        }
    }
    meshes=source;
    // 每個玩家獨佔一個 Device，只有本地幾何改變才重新上傳。
    scene.asset_digest=std::to_string(++revision);
}

static Constants project(const View& v) {
    if(!(v.far_z>v.near_z && v.near_z>0 && std::isfinite(v.focal) && v.focal>0))
        throw Error("INVALID_ARGUMENT","Invalid player camera");
    const auto r=v.right*(2*v.focal/v.w),u=v.up*(2*v.focal/v.h);
    const auto f=v.forward,s=v.sun;
    const float z=v.near_z/(v.far_z-v.near_z);
    // 相機相對座標與反向 Z。forward.w 的 24 個有效位元儲存天空交界色。
    return {{r.x,r.y,r.z,0,u.x,u.y,u.z,0,-f.x*z,-f.y*z,-f.z*z,v.far_z*z,f.x,f.y,f.z,0},
            {f.x,f.y,f.z,float(rgb(v.haze)&0xffffffu)},{s.x,s.y,s.z,v.rain?3.f:2.f}};
}

void PlayerGPU::draw(uint32_t* pixels,int width,int height,const J& world,const J& session) {
    if(!pixels||width<=0||height<=0) return;
    const auto v=make_view(pixels,width,height,world,session);
    load_meshes(world.at("meshes"));
    scene.constants=project(v);
    if(world.contains("lights"))preview_lights(scene.constants,world.at("lights"),{v.eye.x,v.eye.y,v.eye.z});
    scene.instances.clear();
    scene.draws.clear();
    const auto& nodes=world.at("nodes");
    std::map<std::string,Matrix> transforms;
    std::map<std::string,std::map<size_t,std::vector<Instance>>> groups;
    Vec lamp;
    uint32_t next=0;
    const auto& materials=world.at("materials");
    for(const auto& [id,n]:nodes.items()) {
        if(!n.value("visible",true)||!n.contains("mesh")||!n.at("mesh").is_string()) continue;
        auto m=world_matrix(nodes,n,transforms);
        if(id=="Beacon_Lamp") lamp=v.camera({m[3],m[7],m[11]});
        m[3]-=v.eye.x; m[7]-=v.eye.y; m[11]-=v.eye.z;
        const auto& mesh=n.at("mesh").get_ref<const std::string&>();
        if(!spans.contains(mesh))throw Error("INVALID_ARGUMENT","Missing player mesh",{{"mesh",mesh}});
        Instance obj{};
        std::copy(m.begin(),m.end(),obj.model);
        // 餘因子矩陣保留非均勻縮放與鏡射後三角形的朝向。
        Vec a{m[0],m[1],m[2]},b{m[4],m[5],m[6]},c{m[8],m[9],m[10]};
        auto normal=obj.normal;
        for(auto row:{cross3(b,c),cross3(c,a),cross3(a,b)}) {
            normal[0]=row.x; normal[1]=row.y; normal[2]=row.z;
            normal+=4;
        }
        obj.id=++next;
        // 顯示用的光柱與雨絲不投影。自發光的實體（如屋簷）仍能擋住日光。
        obj.no_sun_cast=id=="tower/beam"||id.starts_with("rain/");
        auto& batches=groups[mesh];
        for(const auto& [slot,range]:spans.at(mesh)) {
            auto key=material_key(n,id,slot);
            Vec paint{.384f,.384f,.384f};
            if(auto it=materials.find(key);it!=materials.end()&&it->contains("base_color")&&it->at("base_color").size()>=3)
                paint=xyz(it->at("base_color"));
            obj.color[0]=paint.x; obj.color[1]=paint.y; obj.color[2]=paint.z;
            const bool glow=key.starts_with("glow/")||id=="fuse"||id.starts_with("rain/");
            obj.color[3]=id=="ocean"?2.f:glow?(id=="Beacon_Lamp"?3.f:1.f):0.f;
            batches[slot].push_back(obj);
        }
    }
    for(auto& [key,batches]:groups)for(auto& [slot,batch]:batches) {
        Draw draw=spans.at(key).at(slot);
        draw.first_instance=uint32_t(scene.instances.size());
        draw.instance_count=uint32_t(batch.size());
        scene.instances.insert(scene.instances.end(),batch.begin(),batch.end());
        scene.draws.push_back(draw);
    }
    const auto frame=device->draw(scene,width,height,true);
    if(frame.display_rgba.size()!=size_t(width)*height*4)
        throw Error("WORKER_LOST","Incomplete player display readback");
    const auto* src=reinterpret_cast<const uint8_t*>(frame.display_rgba.data());
    for(int y=0;y<height;++y) std::fill_n(pixels+y*width,width,v.sky_pixel(y));
    v.sunlight();
    bool lampVisible=false;
    for(size_t i=0;i<size_t(width)*height;++i,src+=4) {
        if(src[3] && src[3]<255) lampVisible=true;
        if(src[3]) pixels[i]=0xff000000u|(uint32_t(src[0])<<16)|(uint32_t(src[1])<<8)|src[2];
    }
    if(lampVisible&&session.value("beacon",false)&&lamp.z>v.near_z)
        v.glow(lamp,{110,78,26},std::clamp(v.focal*4.f/lamp.z,18.f,.4f*height+18));
}
}
