#include "scene.hpp"
#include "preview_lights.hpp"
#ifdef _WIN32
#include <windows.h>
#include <wincrypt.h>
#include <wincodec.h>
#include <wrl/client.h>
#else
#include "linux/texture.hpp"
#endif
#include <algorithm>
#include <cmath>
#include <limits>
#include <map>
#include <set>

#ifdef _WIN32
#pragma comment(lib,"windowscodecs.lib")
#pragma comment(lib,"ole32.lib")
#pragma comment(lib,"crypt32.lib")
#endif

namespace b3d::render {
namespace {
using U=uint32_t;
using V=std::array<double,3>;
using M=std::array<double,16>;
#ifdef _WIN32
using Microsoft::WRL::ComPtr;
#endif

void check(bool valid,const char* reason) {
    if (!valid) throw Error("INVALID_ARGUMENT",reason);
}
U size32(size_t n) {
    if (n>UINT32_MAX) throw Error("RESOURCE_EXHAUSTED","Asset buffer exceeds uint32 capacity");
    return static_cast<U>(n);
}
U index(const J& j) {
    check(j.is_number_integer() && j>=0 && j<=UINT32_MAX,"Invalid mesh index");
    return j.get<U>();
}
float f32(double x) {
    check(std::isfinite(x) && std::abs(x)<=std::numeric_limits<float>::max(),"Invalid GPU scalar");
    return static_cast<float>(x);
}
V minus(V a,V b) { return {a[0]-b[0],a[1]-b[1],a[2]-b[2]}; }
V cross(V a,V b) { return {a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]}; }
double dot(V a,V b) { return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]; }
V unit(V a) {
    double d=std::sqrt(dot(a,a));
    check(d>0 && std::isfinite(d),"Invalid normal");
    return {a[0]/d,a[1]/d,a[2]/d};
}
V column(const M& m,int i) { return {m[i],m[i+4],m[i+8]}; }
M product(const M& a,const M& b) {
    M c{};
    for(int i=0;i<4;++i) for(int j=0;j<4;++j) for(int k=0;k<4;++k)
        c[4*i+j]+=a[4*i+k]*b[4*k+j];
    return c;
}
struct Transform {
    M model;
    V normal[3];
    bool mirrored;
};

Transform transform(M m) {
    for (double x:m) check(std::isfinite(x),"Non-finite transformation");
    check(m[12]==0 && m[13]==0 && m[14]==0 && m[15]==1,"Expected affine transformation");
    V x=column(m,0),y=column(m,1),z=column(m,2);
    double determinant=dot(x,cross(y,z));
    check(determinant!=0 && std::isfinite(determinant),"Singular transformation");
    Transform result{m,{cross(y,z),cross(z,x),cross(x,y)},determinant<0};
    for (auto& n:result.normal) for(double& v:n) v/=determinant;
    return result;
}

using Poses=std::map<std::string,Transform>;
Poses world_transforms(const J& nodes) {
    Poses result;
    check(nodes.is_object(),"Expected asset nodes");
    for (const auto& [name,_]:nodes.items()) {
        std::vector<std::string> path;
        std::set<std::string> seen;
        auto id=name;
        while(!result.contains(id)) {
            check(seen.insert(id).second,"Parent cycle");
            path.push_back(id);
            const auto& node=nodes.at(id);
            if (!node.contains("parent") || node.at("parent").is_null()) break;
            id=node.at("parent").get<std::string>();
        }
        while(!path.empty()) {
            auto& key=path.back();
            const auto& node=nodes.at(key);
            const auto& matrix=node.at("matrix");
            check(matrix.size()==16,"Expected 4x4 matrix");
            auto m=matrix.get<M>();
            if (node.contains("parent") && !node.at("parent").is_null())
                m=product(result.at(node.at("parent").get<std::string>()).model,m);
            result.emplace(key,transform(m));
            path.pop_back();
        }
    }
    return result;
}

struct Box {
    V low{INFINITY,INFINITY,INFINITY}, high{-INFINITY,-INFINITY,-INFINITY};
    void include(V p) {
        for(int i=0;i<3;++i) {
            check(std::isfinite(p[i]),"Non-finite vertex");
            low[i]=std::min(low[i],p[i]);
            high[i]=std::max(high[i],p[i]);
        }
    }
    void include(const Box& bounds,const M& m) {
        for(int i=0;i<8;++i) {
            V p=column(m,3);
            for (int j=0;j<3;++j) for (int k=0;k<3;++k)
                p[j]+=m[4*j+k]*((i&(1<<k))?bounds.high[k]:bounds.low[k]);
            include(p);
        }
    }
};

struct Mesh {
    Box box;
    std::map<U,std::vector<U>> slots;
    std::map<std::pair<U,bool>,U> offsets;
    bool textured;
    U offset(Scene& scene,U slot,bool mirrored) {
        auto [it,add]=offsets.try_emplace({slot,mirrored},size32(scene.indices.size()));
        if(add) {
            const auto& indices=slots.at(slot);
            size32(scene.indices.size()+indices.size());
            scene.indices.insert(scene.indices.end(),indices.begin(),indices.end());
            if(mirrored) for(size_t i=it->second;i<scene.indices.size();i+=3)
                std::swap(scene.indices[i+1],scene.indices[i+2]);
        }
        return it->second;
    }
};

Mesh mesh(Scene& s,const J& data) {
    Mesh result{};
    const J empty=J::array();
    const auto& p=data.at("positions");
    const auto& indices=data.at("indices");
    const auto& n=data.contains("normals")?data.at("normals"):empty;
    const auto& uv=data.contains("uv")?data.at("uv"):empty;
    const auto& slots=data.contains("slots")?data.at("slots"):empty;
    check(!indices.empty() && indices.size()%3==0 && (slots.empty() || slots.size()==indices.size()/3),
          "Invalid triangle list");
    check((n.empty() || n.size()==p.size()) && (uv.empty() || uv.size()==p.size()),"Invalid vertex attributes");
    result.textured=!uv.empty();
    auto vertex=[&](U i,V normal) {
        V position=p.at(i).get<V>();
        result.box.include(position);
        Vertex v{};
        for(int k=0;k<3;++k) {
            v.position[k]=f32(position[k]);
            v.normal[k]=f32(normal[k]);
        }
        if(!uv.empty()) {
            v.uv[0]=f32(uv.at(i).at(0).get<double>());
            v.uv[1]=f32(1-uv.at(i).at(1).get<double>());
        }
        s.vertices.push_back(v);
    };
    U base=size32(s.vertices.size());
    size32(s.vertices.size()+(n.empty()?indices.size():p.size()));
    if(!n.empty()) for(U i=0;i<p.size();++i) vertex(i,unit(n.at(i).get<V>()));
    for(size_t i=0;i<indices.size();i+=3) {
        U a=index(indices.at(i)),b=index(indices.at(i+1)),c=index(indices.at(i+2));
        check(a<p.size() && b<p.size() && c<p.size(),"Index beyond vertex buffer");
        auto& group=result.slots[slots.empty()?0:index(slots.at(i/3))];
        if(n.empty()) {
            V x=p.at(a).get<V>(),y=p.at(b).get<V>(),z=p.at(c).get<V>();
            V normal=unit(cross(minus(y,x),minus(z,x)));
            for (U k:{a,b,c}) {
                group.push_back(size32(s.vertices.size()));
                vertex(k,normal);
            }
        } else group.insert(group.end(),{base+a,base+b,base+c});
    }
    return result;
}

// 僅在記憶體解碼已固定的資產，不從 URI 另取資料。
#ifdef _WIN32
struct Apartment {
    HRESULT hr=CoInitializeEx(nullptr,COINIT_MULTITHREADED);
    ~Apartment() { if(SUCCEEDED(hr)) CoUninitialize(); }
};
#endif
struct Image {
    U width,height,layer;
    std::vector<uint8_t> rgba;
};
constexpr uint64_t texture_limit=256ull<<20;
void budget(uint64_t bytes) {
    if(bytes>texture_limit) throw Error("RESOURCE_EXHAUSTED","Texture array exceeds budget",
                                      {{"required",bytes},{"available",texture_limit}});
}
Image decode_texture(const J& texture,U layer,U& side,U layers) {
#ifdef _WIN32
    Apartment apartment;
    check(SUCCEEDED(apartment.hr) || apartment.hr==RPC_E_CHANGED_MODE,"COM initialization failed");
    auto& data=texture.at("data").get_ref<const std::string&>();
    budget(data.size());
    DWORD length=size32(data.size());
    std::vector<BYTE> bytes(length);
    check(CryptStringToBinaryA(data.data(),length,CRYPT_STRING_BASE64|CRYPT_STRING_STRICT,
                               bytes.data(),&length,nullptr,nullptr) && length,"Invalid base64 texture");
    ComPtr<IWICImagingFactory> factory;
    ComPtr<IWICStream> stream;
    ComPtr<IWICBitmapDecoder> decoder;
    ComPtr<IWICBitmapFrameDecode> source;
    ComPtr<IWICFormatConverter> rgba;
    GUID format{};
    Image out{0,0,layer,{}};
    check(SUCCEEDED(CoCreateInstance(CLSID_WICImagingFactory,nullptr,CLSCTX_INPROC_SERVER,IID_PPV_ARGS(&factory)))
          && SUCCEEDED(factory->CreateStream(&stream))
          && SUCCEEDED(stream->InitializeFromMemory(bytes.data(),length))
          && SUCCEEDED(factory->CreateDecoderFromStream(stream.Get(),nullptr,WICDecodeMetadataCacheOnDemand,&decoder))
          && SUCCEEDED(decoder->GetContainerFormat(&format))
          && (format==GUID_ContainerFormatPng || format==GUID_ContainerFormatJpeg || format==GUID_ContainerFormatBmp)
          && SUCCEEDED(decoder->GetFrame(0,&source))
          && SUCCEEDED(source->GetSize(&out.width,&out.height)) && out.width && out.height,
          "Expected a valid PNG, JPEG or BMP texture");
    side=std::max({side,out.width,out.height});
    check(side<=16384,"Texture too large");
    budget(uint64_t(side)*side*4*layers);
    out.rgba.resize(size_t(out.width)*out.height*4);
    check(SUCCEEDED(factory->CreateFormatConverter(&rgba))
          && SUCCEEDED(rgba->Initialize(source.Get(),GUID_WICPixelFormat32bppRGBA,WICBitmapDitherTypeNone,
                                        nullptr,0,WICBitmapPaletteTypeCustom))
          && SUCCEEDED(rgba->CopyPixels(nullptr,out.width*4,size32(out.rgba.size()),out.rgba.data())),
          "Texture conversion failed");
    return out;
#else
    const auto& data=texture.at("data").get_ref<const std::string&>();
    budget(data.size());
    Image out{0,0,layer,{}};
    out.rgba=linux_texture(data,out.width,out.height,side,layers,texture_limit);
    return out;
#endif
}

struct Textures {
    std::map<std::string,Image> layers;
    void build(Scene& scene,const J& asset,const std::set<std::string>& ids) {
        scene.texture_count=size32(ids.size()+1);
        check(scene.texture_count<=2048,"Too many texture layers");
        U side=1;
        for(auto& key:ids) {
            if(!asset.contains("textures") || !asset.at("textures").contains(key))
                throw Error("MISSING_DEPENDENCY","Missing texture",{{"texture_id",key}});
            layers.emplace(key,decode_texture(asset.at("textures").at(key),size32(layers.size()+1),side,scene.texture_count));
        }
        // 若只多一欄，末欄同時是首尾兩種邊界，須另留位置。
        for(const auto& [_,image]:layers) {
            if(image.width+1==side || image.height+1==side) {
                side+=2;
                budget(uint64_t(side)*side*4*scene.texture_count);
                break;
            }
        }
        scene.texture_size=side;
        scene.rgba.assign(size_t(side)*side*4*scene.texture_count,255);
        // 以原解析度重複取樣。陣列最後一列和一行保留週期接縫所需的邊界值。
        for(auto& [_,image]:layers) {
            auto [w,h]=std::pair{image.width,image.height};
            for(U y=0;y<side;++y) for(U x=0;x<side;++x) {
                U sx=x==side-1?w-1:x%w,sy=y==side-1?h-1:y%h;
                auto* p=image.rgba.data()+4*(sy*w+sx);
                auto* dst=scene.rgba.data()+4*((image.layer*side+y)*side+x);
                std::copy_n(p,4,dst);
            }
            std::vector<uint8_t>().swap(image.rgba);
        }
    }
};

CameraSpec camera_spec(const J& asset,const Poses& poses,const Box& box,const std::string& id,double aspect) {
    CameraSpec cam;
    cam.aspect=aspect;
    const auto& nodes=asset.at("nodes");
    for(const auto& [name,node]:nodes.items()) {
        if(node.value("visible",true) && node.contains("light") && node.at("light").is_object()
           && node.at("light").value("type","")=="SUN") {
            cam.light=column(poses.at(name).model,2);
            break;
        }
    }
    if(id=="main" && asset.contains("camera") && asset.at("camera").is_object()) {
        const auto& c=asset.at("camera");
        cam.eye=c.at("origin_m").get<V>();
        cam.forward=c.at("forward").get<V>();
        cam.up=c.at("up").get<V>();
        cam.near_m=c.at("near_m");
        cam.far_m=c.at("far_m");
        cam.height_m=c.value("height_m",8.);
        cam.fov_y_rad=c.value("fov_y_rad",0.);
        return cam;
    }
    if(nodes.contains(id) && nodes.at(id).contains("camera") && nodes.at(id).at("camera").is_object()) {
        const auto& c=nodes.at(id).at("camera");
        const auto& m=poses.at(id).model;
        auto x=column(m,0),y=column(m,1),z=column(m,2);
        check(std::abs(dot(x,x)-1)<1e-5 && std::abs(dot(y,y)-1)<1e-5 && std::abs(dot(z,z)-1)<1e-5
              && std::abs(dot(x,y))<1e-5 && std::abs(dot(x,z))<1e-5 && std::abs(dot(y,z))<1e-5
              && !poses.at(id).mirrored,"Expected rigid camera transform");
        cam.eye=column(m,3);
        cam.up=y;
        cam.forward=minus({},z);
        auto type=c.at("type").get<std::string>();
        if(type=="perspective" || type=="orthographic") {
            const auto& projection=c.at(type);
            cam.near_m=projection.at("znear");
            cam.far_m=projection.value("zfar",10000.);
            if(type=="perspective") cam.fov_y_rad=projection.at("yfov");
            else cam.height_m=2*projection.at("ymag").get<double>();
        } else {
            check(type=="PERSP" || type=="ORTHO","Unsupported camera projection");
            cam.near_m=c.at("clip_start");
            cam.far_m=c.at("clip_end");
            auto fit=c.value("sensor_fit","AUTO");
            bool horizontal=fit=="HORIZONTAL" || (fit=="AUTO" && aspect>=1);
            auto scale=horizontal?1/aspect:1;
            if(type=="ORTHO") cam.height_m=scale*c.at("ortho_scale").get<double>();
            else {
                auto sensor=fit=="VERTICAL"?c.value("sensor_height",24.):c.value("sensor_width",36.);
                cam.fov_y_rad=2*std::atan(scale*sensor/(2*c.at("lens").get<double>()));
            }
        }
        check(type=="ORTHO" || type=="orthographic" || cam.fov_y_rad>0,"Expected positive field of view");
        return cam;
    }
    if(id!="main") throw Error("NOT_FOUND","Unknown asset camera",{{"camera_id",id}});
    if(!std::isfinite(box.low[0])) return cam;
    V d=minus(box.high,box.low);
    double radius=std::max(.001,std::sqrt(dot(d,d))*.5);
    cam.forward=unit({-.55,1,-.65});
    cam.up={0,0,1};
    for(int i=0;i<3;++i) cam.eye[i]=box.low[i]+.5*d[i]-3*radius*cam.forward[i];
    cam.height_m=2.1*radius/std::min(aspect,1.);
    cam.near_m=.1*radius;
    cam.far_m=5*radius;
    return cam;
}

const J& material(const J& asset,const std::string& key) {
    static const auto white=J::object();
    if(key.empty()) return white;
    if(!asset.contains("materials") || !asset.at("materials").contains(key))
        throw Error("MISSING_DEPENDENCY","Missing material",{{"material_id",key}});
    return asset.at("materials").at(key);
}
std::string binding(const J& node,U slot) {
    if(!node.contains("materials") || node.at("materials").empty()) {
        check(slot==0,"Missing material slots");
        return {};
    }
    const auto& key=node.at("materials").at(slot);
    return key.is_null()?std::string{}:key.get<std::string>();
}

std::set<std::string> inspect_materials(const J& asset,const std::set<std::string>& keys,J& losses) {
    std::set<std::string> textures;
    for(auto& key:keys) {
        auto& m=material(asset,key);
        auto loss=[&](const char* channel) { losses.push_back({{"material_id",key},{"channel",channel}}); };
        if(m.value("metallic",0.)!=0) loss("metallic");
        if(m.value("roughness",.5)!=.5) loss("roughness");
        if(m.contains("base_color") && m.at("base_color").size()>3 && m.at("base_color").at(3)!=1) loss("alpha");
        if(m.contains("emissive") && m.value("emission_strength",1.)!=0 && m.at("emissive")!=J::array({0,0,0}))
            loss("emissive");
        for(auto field:{"normal_texture","emissive_texture","metallic_texture","roughness_texture",
                        "metallic_roughness_texture","occlusion_texture"})
            if(m.contains(field) && !m.at(field).is_null()) loss(field);
        if(m.contains("texture") && !m.at("texture").is_null()) {
            textures.insert(m.at("texture").get<std::string>());
            auto space=m.value("texture_color_space","sRGB");
            if(space!="sRGB" && space!="srgb") loss("texture_color_space");
        }
    }
    return textures;
}

Scene convert(const J& asset,const J& view,U width,U height,const std::string& shading,bool allow_degraded) {
    check(width && height && (shading=="preview" || shading=="unlit"),"Invalid render request");
    Scene s;
    const auto& nodes=asset.at("nodes");
    auto poses=world_transforms(nodes);
    std::map<std::string,Mesh> meshes;
    std::set<std::string> materials;
    J losses=J::array();
    Box bounds;
    auto drawable=[](const J& n) {return n.value("visible",true) && n.contains("mesh") && !n.at("mesh").is_null();};
    for(const auto& [id,node]:nodes.items()) {
        if(!drawable(node)) continue;
        auto key=node.at("mesh").get<std::string>();
        if(!meshes.contains(key)) {
            const auto& data=asset.at("meshes").at(key);
            if(data.contains("tangents") && !data.at("tangents").empty())
                losses.push_back({{"mesh_id",key},{"channel","tangents"}});
            meshes.emplace(key,mesh(s,data));
        }
        auto& geometry=meshes.at(key);
        bounds.include(geometry.box,poses.at(id).model);
        for(const auto& [slot,_]:geometry.slots) materials.insert(binding(node,slot));
    }
    auto ids=inspect_materials(asset,materials,losses);
    if(!allow_degraded && !losses.empty())
        throw Error("CAPABILITY_UNAVAILABLE","Unsupported asset channels",{{"degraded",losses}});
    Textures textures;
    textures.build(s,asset,ids);
    auto camera_id=view.at("camera_id").get<std::string>();
    auto cam=camera_spec(asset,poses,bounds,camera_id,double(width)/height);
    setup_camera(s,cam);
    s.camera["camera_id"]=camera_id;
    s.camera["degraded"]=std::move(losses);
    s.constants.light[3]=shading=="preview"?1.f:0.f;
    if(shading=="preview"){
        J lights=asset.value("lights",J::array());
        if(!asset.contains("lights"))for(const auto& [id,node]:nodes.items()){
            if(!node.value("visible",true)||!node.contains("light")||!node.at("light").is_object())continue;
            auto lamp=node.at("light");
            if(lamp.value("kind","")!="point"||lamp.value("unit","")!="cd")continue;
            lamp["id"]=id;
            lamp["position"]=column(poses.at(id).model,3);
            lights.push_back(std::move(lamp));
        }
        if(!lights.empty()){
            preview_lights(s.constants,lights,cam.eye);
            s.camera["preview_lights"]=lights;
            s.camera["preview_near_radius_m"]=.1;
            s.camera["preview_lamp_ev"]=-3;
        }
    }
    s.mapping=J::array();
    size_t culled=0;
    auto version=asset.contains("manifest_digest")?asset.at("manifest_digest").get<std::string>():sha256(asset.dump());
    for(const auto& [id,node]:nodes.items()) {
        if(!drawable(node)) continue;
        auto& geometry=meshes.at(node.at("mesh").get<std::string>());
        auto& pose=poses.at(id);
        Instance model{};
        model.id=size32(s.mapping.size()+1);
        s.mapping.push_back({{"id",model.id},{"world_id",view.at("world_id")},{"instance_id",view.at("instance_id")},
                             {"entity_id",id},{"draw_key",id},{"asset_version",version}});
        for(int i=0;i<3;++i) {
            for(int j=0;j<3;++j) {
                model.model[4*i+j]=f32(pose.model[4*i+j]);
                model.normal[4*i+j]=f32(pose.normal[j][i]);
            }
            model.model[4*i+3]=f32(pose.model[4*i+3]-cam.eye[i]);
        }
        model.model[15]=model.normal[15]=1;
        if(!view.value("include_casters",false) && !in_frustum(s,model,geometry.box.low,geometry.box.high)) {
            ++culled;
            continue;
        }
        for(auto& [slot,indices]:geometry.slots) {
            Instance instance=model;
            auto& m=material(asset,binding(node,slot));
            for(int i=0;i<3;++i)
                instance.color[i]=m.contains("base_color")?f32(m.at("base_color").at(i).get<double>()):1.f;
            instance.color[3]=1;
            if(m.contains("texture") && !m.at("texture").is_null()) {
                check(geometry.textured,"Textured mesh has no UV coordinates");
                auto& texture=textures.layers.at(m.at("texture").get<std::string>());
                instance.texture=texture.layer;
                instance.normal[3]=float(texture.width)/s.texture_size;
                instance.normal[7]=float(texture.height)/s.texture_size;
            }
            auto first=geometry.offset(s,slot,pose.mirrored);
            if(s.draws.empty() || s.draws.back().first_index!=first)
                s.draws.push_back({first,size32(indices.size()),size32(s.instances.size()),0});
            ++s.draws.back().instance_count;
            s.instances.push_back(instance);
        }
    }
    s.camera["visible_instances"]=s.mapping.size()-culled;
    s.camera["culled_instances"]=culled;
    // 全部剔除時只清除附件，為兩個後端保留最小可繫結緩衝。
    if(s.vertices.empty()) s.vertices.emplace_back();
    if(s.indices.empty()) s.indices.push_back(0);
    if(s.instances.empty()) s.instances.emplace_back();
    digest_assets(s);
    return s;
}
} // namespace

Scene assets_scene(const J& asset,const J& view,U width,U height,const std::string& shading,bool allow_degraded) {
    try {
        return convert(asset,view,width,height,shading,allow_degraded);
    } catch(const J::exception& e) {
        throw Error("INVALID_ARGUMENT","Malformed asset or view",{{"reason",e.what()}});
    }
}
} // namespace b3d::render
