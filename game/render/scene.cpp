#include "scene.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <limits>
#include <map>
#include <numbers>

namespace b3d::render {
namespace {
using std::numbers::pi;
using U = uint32_t;

void require(bool ok, const char* message) {
    if (!ok) throw Error("INVALID_ARGUMENT", message);
}
U count(size_t n) {
    if (n > UINT32_MAX) throw Error("RESOURCE_EXHAUSTED", "Scene exceeds uint32 capacity");
    return static_cast<U>(n);
}
float narrow(double n) {
    require(std::isfinite(n) && std::abs(n)<=std::numeric_limits<float>::max(), "Invalid GPU scalar");
    return static_cast<float>(n);
}
struct Vec {
    double x,y,z;
    Vec operator+(Vec v) const { return {x+v.x,y+v.y,z+v.z}; }
    Vec operator-(Vec v) const { return {x-v.x,y-v.y,z-v.z}; }
    Vec operator*(double s) const { return {x*s,y*s,z*s}; }
    Vec operator/(double s) const { return *this*(1/s); }
    J array() const { return {x,y,z}; }
    void write(float* p) const { p[0]=narrow(x); p[1]=narrow(y); p[2]=narrow(z); }
};
constexpr Vec X{1,0,0}, Y{0,1,0}, Z{0,0,1};
double dot(Vec a,Vec b) { return a.x*b.x + a.y*b.y + a.z*b.z; }
Vec cross(Vec a,Vec b) { return {a.y*b.z-a.z*b.y,a.z*b.x-a.x*b.z,a.x*b.y-a.y*b.x}; }
Vec unit(Vec p) {
    double d=std::sqrt(dot(p,p));
    require(d>0 && std::isfinite(d),"Degenerate vector");
    return p/d;
}

struct Camera {
    double aspect;
    Vec eye{0,0,8}, forward{0,0,-1}, vertical=Y;
    double near_m=1, far_m=8, height=8, fov=0;
    Vec light{-.2,-.66,.9};

    // 世界點先減 eye。視軸指向 -Z，視深為正。矩陣逐列送入 HLSL。
    void project(Scene& scene) const {
        require(std::isfinite(aspect) && std::isfinite(far_m) && std::isfinite(height) &&
                aspect>0 && near_m>0 && far_m>near_m && height>0 && fov>=0 && fov<pi,
                "Invalid projection");
        Vec f=unit(forward), r=unit(cross(f,vertical)), u=cross(r,f);
        auto& c=scene.constants;
        f.write(c.forward);
        unit(light).write(c.light);
        double s=fov ? 1/std::tan(fov*.5) : 2/height;
        double z=(fov ? near_m : 1)/(far_m-near_m);
        require(narrow(s)>0 && narrow(s/aspect)>0 && narrow(z)>0,"Projection outside float range");
        c.vp[3]=c.vp[7]=0;
        (r*(s/aspect)).write(c.vp);
        (u*s).write(c.vp+4);
        (f*(-z)).write(c.vp+8);
        c.vp[11]=narrow(far_m*z);
        (f*(fov ? 1 : 0)).write(c.vp+12);
        c.vp[15]=fov ? 0.f : 1.f;
        J rows=J::array();
        for (int i=0;i<16;i+=4) rows.push_back({c.vp[i],c.vp[i+1],c.vp[i+2],c.vp[i+3]});
        scene.camera={{"origin_m",eye.array()},{"right",r.array()},{"up",u.array()},{"forward",f.array()},
                      {"projection",fov?"perspective":"orthographic"},{"near_m",near_m},{"far_m",far_m},
                      {"aspect",aspect},{"reverse_z",true},{"relative_world_to_clip",std::move(rows)},
                      {"light_direction",unit(light).array()},{fov?"fov_y_rad":"height_m",fov?fov:height}};
    }
};

struct Mesh {
    U first, size;
    Vec lo,hi;
};
struct Placement {
    U mesh;
    Vec center;
    Vec scale{1,1,1};
    double yaw=0;
    U layer=0;
    Vec color{1,1,1};
};

// 只拒絕包圍盒八個角全在同一裁切面外者。邊界交給 GPU 處理。
bool visible(const Mesh& mesh, const Instance& obj, const Constants& camera) {
    U mask=63;
    for (int i=0;i<8;++i) {
        Vec p{i&1?mesh.hi.x:mesh.lo.x,i&2?mesh.hi.y:mesh.lo.y,i&4?mesh.hi.z:mesh.lo.z};
        auto row=[](const float* m,Vec v) {return dot({m[0],m[1],m[2]},v)+m[3];};
        Vec q{row(obj.model,p),row(obj.model+4,p),row(obj.model+8,p)};
        auto m=camera.vp;
        double x=row(m,q),y=row(m+4,q),z=row(m+8,q),w=row(m+12,q);
        double e=1e-6*std::max(1.,std::abs(w));
        mask&=(x< -w-e) | ((x>w+e)<<1) | ((y< -w-e)<<2) | ((y>w+e)<<3) | ((z< -e)<<4) | ((z>w+e)<<5);
        if (!mask) return true;
    }
    return false;
}

struct Builder {
    Scene s;
    std::vector<Mesh> meshes;
    std::map<std::string,Placement> objects;
    // 小島每個實體共用調色盤，在一個 texel 的中心取色。
    std::map<U,U> palette;
    std::map<std::string,std::vector<Vertex>> groups;
    std::string current="island";

    void texture(U side,U layers=1) {
        s.texture_size=side;
        s.texture_count=layers;
        s.rgba.assign(size_t(side)*side*layers*4,255);
    }
    void texel(U i,U rgb) {
        for (U k=0;k<3;++k) s.rgba.at(4ull*i+k)=uint8_t(rgb>>(16-8*k));
    }
    void group(const std::string& key) { current=key; }
    void triangle(Vec a,Vec b,Vec c,U rgb) {
        U index=palette.try_emplace(rgb,count(palette.size())).first->second;
        U side=s.texture_size;
        require(index<side*side,"Palette full");
        texel(index,rgb);
        auto n=unit(cross(b-a,c-a));
        auto& out=groups[current];
        for (auto p : {a,b,c}) {
            auto& v=out.emplace_back();
            p.write(v.position);
            n.write(v.normal);
            v.uv[0]=narrow((index%side+.5)/side);
            v.uv[1]=narrow((index/side+.5)/side);
        }
    }
    void quad(Vec center,Vec right,Vec up) {
        U i=count(s.vertices.size());
        auto n=unit(cross(right,up));
        for (int j=0;j<4;++j) {
            auto& v=s.vertices.emplace_back();
            (center+right*((j&1)-.5)+up*(.5-(j>>1))).write(v.position);
            n.write(v.normal);
            v.uv[0]=float(j&1);
            v.uv[1]=float(j>>1);
        }
        s.indices.insert(s.indices.end(),{i,i+2,i+1,i+1,i+2,i+3});
    }
    U finish_mesh(U start) {
        U end=count(s.indices.size());
        require(end>start && (end-start)%3==0,"Invalid triangle list");
        Mesh mesh{start,end-start,{},{}};
        for (U i=start;i<end;++i) {
            require(s.indices[i]<s.vertices.size(),"Index out of range");
            auto& v=s.vertices[s.indices[i]];
            auto p=v.position;
            if (i==start) mesh.lo=mesh.hi={p[0],p[1],p[2]};
            mesh.lo={std::min(mesh.lo.x,double(p[0])),std::min(mesh.lo.y,double(p[1])),std::min(mesh.lo.z,double(p[2]))};
            mesh.hi={std::max(mesh.hi.x,double(p[0])),std::max(mesh.hi.y,double(p[1])),std::max(mesh.hi.z,double(p[2]))};
            require(std::isfinite(v.uv[0]) && std::isfinite(v.uv[1]),"Non-finite UV");
        }
        meshes.push_back(mesh);
        return count(meshes.size()-1);
    }
    U plane() {
        U start=count(s.indices.size());
        quad({},X,Y);
        return finish_mesh(start);
    }
    U cube() {
        U start=count(s.indices.size());
        for (double sign : {1.,-1.}) {
            quad(X*(.5*sign),Y*sign,Z);
            quad(Y*(.5*sign),Z*sign,X);
            quad(Z*(.5*sign),X*sign,Y);
        }
        return finish_mesh(start);
    }
    void pack_groups() {
        for (auto& [name,list] : groups) {
            U start=count(s.indices.size());
            for (auto& v:list) {
                s.indices.push_back(count(s.vertices.size()));
                s.vertices.push_back(v);
            }
            objects[name]={finish_mesh(start),{}};
        }
    }
    void submit(const Camera& camera,const J& view) {
        s.mapping=J::array();
        const bool include_casters=view.value("include_casters",false);
        count(objects.size());
        std::map<U,U> mirrored;
        for (auto& [name,p] : objects) {
            Instance obj{};
            obj.id=count(s.mapping.size()+1);
            obj.texture=p.layer;
            require(obj.texture<s.texture_count,"Texture index out of range");
            p.color.write(obj.color);
            obj.color[3]=1;
            s.mapping.push_back({{"id",obj.id},{"world_id",view.at("world_id")},{"instance_id",view.at("instance_id")},
                {"entity_id","counter"},{"draw_key",name},{"asset_version","builtin.m07.1"}});
            Vec t=p.center-camera.eye;
            auto [x,y,z]=p.scale;
            require(std::isfinite(x*y*z) && x*y*z!=0,"Singular transform");
            auto transform=[&](float* m,double a,double b,double c) {
                double co=std::cos(p.yaw),si=std::sin(p.yaw);
                Vec{a*co,-b*si,0}.write(m);
                Vec{a*si,b*co,0}.write(m+4);
                m[10]=narrow(c);
                m[15]=1;
            };
            transform(obj.model,x,y,z);
            obj.model[3]=narrow(t.x);
            obj.model[7]=narrow(t.y);
            obj.model[11]=narrow(t.z);
            transform(obj.normal,1/x,1/y,1/z);
            auto mesh=meshes.at(p.mesh);
            if (x*y*z<0) {
                auto [it,fresh]=mirrored.try_emplace(p.mesh,count(s.indices.size()));
                if (fresh) {
                    for (U i=mesh.first;i<mesh.first+mesh.size;i+=3)
                        s.indices.insert(s.indices.end(),{s.indices[i],s.indices[i+2],s.indices[i+1]});
                }
                mesh.first=it->second;
            }
            if (!include_casters && !visible(mesh,obj,s.constants)) continue;
            if (s.draws.empty() || s.draws.back().first_index!=mesh.first)
                s.draws.push_back({mesh.first,mesh.size,count(s.instances.size()),0});
            ++s.draws.back().instance_count;
            s.instances.push_back(obj);
        }
        s.camera["visible_instances"]=s.instances.size();
        s.camera["culled_instances"]=objects.size()-s.instances.size();
        if (s.asset_digest.empty()) digest_assets(s);
    }
};

#include "island.inl"

// 只快取內建的固定網格及色票，不保留任何世界、拍攝結果或操作者資料。
// 每次拍攝各自產生變換、編號、剔除結果與繪製列表。
const Builder& island_geometry() {
    static const auto geometry=[] {
        Builder b;
        b.texture(128);
        island(b);
        b.pack_groups();
        b.groups.clear();
        b.palette.clear();
        digest_assets(b.s);
        return b;
    }();
    return geometry;
}

Camera grid_camera(double aspect,double seconds) {
    require(std::isfinite(seconds),"Invalid path time");
    Camera cam{aspect};
    cam.eye={0,-14,50};
    cam.forward={0,14,-50};
    cam.far_m=100;
    cam.height=std::max(42.,66./aspect);
    double phase=2*pi*std::fmod(seconds,12.)/12;
    cam.vertical={.063*std::sin(phase),1,0};
    cam.height*=1+.025*std::cos(phase);
    return cam;
}

void grid(Builder& b) {
    U cube=b.cube();
    b.texture(512,16);
    constexpr U paints[]={0xe98547,0xffbc55,0x46baa9,0x388aa2,0x99c55e,0xf06156,0xffdd76,0x84d8c8,
                          0x4785ca,0x797dd7,0x9871be,0xc77398,0xff9c6a,0x83b7d4,0x659baf,0xf3dbc4};
    for (U layer=0;layer<16;++layer) {
        for (U y=0;y<512;++y) for (U x=0;x<512;++x) {
            U color=paints[layer];
            if (((x/64)^(y/64))&1) color-=((color>>2)&0x3f3f3f);
            b.texel((layer*512+y)*512+x,color);
        }
    }
    for (U i=0;i<1024;++i) {
        auto name="grid/"+std::to_string(10000+i).substr(1);
        b.objects[name]={cube,{(i%32-15.5)*1.9,(i/32-15.5)*1.18,0},{1,1,1},0,i%16};
    }
}

void calibration(Builder& b,double angle) {
    b.texture(16,2);
    constexpr U colors[]={0xff0000,0x00ff00,0x0000ff,0xffff00};
    for (U i=0;i<256;++i) b.texel(i,colors[(i/128)*2+(i%16)/8]);
    U plane=b.plane(),cube=b.cube();
    b.objects["a/quad"]={plane,{0,0,4},{6,6,1}};
    b.objects["b/mirror"]={cube,{0,0,5},{-1.5,1.5,1},angle,1,{.95,.38,.06}};
    b.objects["c/far"]={plane,{3.5,0,0},{.5,2,1},0,1};
    b.objects["d/hidden"]={cube,{0,0,12}};
}
} // namespace

void digest_assets(Scene& s) {
    // 覆蓋所有可跨幀重用的資料，不含逐視角的 instance 及常數。
    std::string bytes=std::to_string(s.texture_size)+"/"+std::to_string(s.texture_count)+"/"+
                      std::to_string(s.vertices.size())+"/";
    auto append=[&](const auto& data) {
        if (!data.empty()) bytes.append(reinterpret_cast<const char*>(data.data()),data.size()*sizeof(data[0]));
    };
    append(s.vertices);
    append(s.indices);
    append(s.rgba);
    s.asset_digest=sha256(bytes);
}

void setup_camera(Scene& scene,const CameraSpec& spec) {
    auto vec=[](std::array<double,3> v) {return Vec{v[0],v[1],v[2]};};
    Camera c{spec.aspect,vec(spec.eye),vec(spec.forward),vec(spec.up),
             spec.near_m,spec.far_m,spec.height_m,spec.fov_y_rad,vec(spec.light)};
    require(std::isfinite(c.eye.x) && std::isfinite(c.eye.y) && std::isfinite(c.eye.z),"Invalid origin");
    c.project(scene);
}

bool in_frustum(const Scene& scene,const Instance& obj,std::array<double,3> lo,std::array<double,3> hi) {
    Mesh mesh{0,0,{lo[0],lo[1],lo[2]},{hi[0],hi[1],hi[2]}};
    return visible(mesh,obj,scene.constants);
}

void grid_frame(Scene& scene,double seconds) {
    auto camera=grid_camera(scene.camera.at("aspect").get<double>(),seconds);
    camera.project(scene);
    scene.camera["camera_id"]="grid";
    scene.camera["visible_instances"]=scene.instances.size();
    scene.camera["culled_instances"]=scene.mapping.size()-scene.instances.size();
}

Scene make_scene(const J& state,const J& view,U width,U height,const std::string& shading) {
    require(width && height,"Invalid dimensions");
    require(shading=="preview" || shading=="unlit","Unknown shading");
    for (auto field:{"camera_id","world_id","instance_id"})
        require(view.contains(field) && view.at(field).is_string() && view.at(field)!="","Missing view identifier");
#ifdef B3D_HAS_ASSETS
    if (state.contains("asset"))
        return assets_scene(state.at("asset"),view,width,height,shading,state.value("allow_degraded",false));
#endif
    Builder b;
    Camera camera{double(width)/height};
    const auto id=view.at("camera_id").get<std::string>();
    auto counter=state.contains("counter") ? state.at("counter").get<int64_t>() : 0;
    auto angle=(counter%360)*pi/1800.;
    if (id=="main" || id=="harbor") {
        camera.eye=id=="main" ? Vec{10,-24,16.8} : Vec{-17,-19,13.7};
        camera.forward=Vec{0,0,2.8}-camera.eye;
        camera.vertical=Z;
        camera.height=std::max(15.4,16.5/camera.aspect);
        camera.far_m=80;
        b=island_geometry();
        for (auto& [_,p] : b.objects) p.yaw=angle;
    } else if (id=="quad") {
        calibration(b,.32+angle);
    } else if (id=="ray8" || id=="ray9" || id=="ortho") {
        camera.fov=id=="ray8" ? pi/2 : id=="ray9" ? 2*std::atan(9./8) : 0;
        b.texture(1);
        b.objects["ray/plane"]={b.plane(),{0,0,4},{12,12,1}};
    } else if (id=="grid") {
        camera=grid_camera(camera.aspect,0);
        grid(b);
    } else {
        throw Error("NOT_FOUND","Camera not in snapshot",{{"camera_id",id}});
    }
    camera.project(b.s);
    b.s.camera["camera_id"]=id;
    b.s.constants.light[3]=shading=="preview" ? 1.f : 0.f;
    b.submit(camera,view);
    return std::move(b.s);
}
} // namespace b3d::render

