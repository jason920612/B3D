#pragma once
#include "../src/api.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <map>
#include <set>
#include <vector>

namespace b3d::play::view {
// Each M8 slot labels a triangle, not a vertex. Geometry is shared across
// instances, while material IDs are resolved separately on each node.
inline std::map<size_t,std::vector<size_t>> material_faces(const J& mesh,const std::string& key) {
    const auto& indices=mesh.at("indices");
    auto it=mesh.find("slots");
    const J* slots=it==mesh.end()?nullptr:&*it;
    if(!indices.is_array()||indices.size()%3||
       (slots&&(!slots->is_array()||(!slots->empty()&&slots->size()!=indices.size()/3))))
        throw Error("INVALID_ARGUMENT","Invalid player triangle slots",{{"mesh",key}});
    std::map<size_t,std::vector<size_t>> groups;
    for(size_t i=0;i<indices.size();i+=3) {
        size_t slot=0;
        if(slots&&!slots->empty()) {
            const auto& value=slots->at(i/3);
            if(!value.is_number_integer()||value.get<uint64_t>()>UINT32_MAX)
                throw Error("INVALID_ARGUMENT","Invalid player material slot",{{"mesh",key},{"triangle",i/3}});
            slot=value.get<size_t>();
        }
        groups[slot].push_back(i);
    }
    return groups;
}
inline std::string material_key(const J& node,const std::string& id,size_t slot) {
    auto it=node.find("materials");
    if(slot==0&&(it==node.end()||it->empty()))return {};
    if(it==node.end()||!it->is_array()||slot>=it->size())
        throw Error("INVALID_ARGUMENT","Missing player material slot",{{"node",id},{"slot",slot}});
    const auto& key=it->at(slot);
    return key.is_null()?std::string{}:key.get<std::string>();
}
struct Vec {
    float x=0,y=0,z=0;
    Vec operator+(Vec b) const { return {x+b.x,y+b.y,z+b.z}; }
    Vec operator-(Vec b) const { return {x-b.x,y-b.y,z-b.z}; }
    Vec operator*(float t) const { return {x*t,y*t,z*t}; }
};
inline Vec xyz(const J& v) {return {v.at(0).get<float>(),v.at(1).get<float>(),v.at(2).get<float>()};}
inline Vec cross3(Vec a,Vec b) {return {a.y*b.z-a.z*b.y,a.z*b.x-a.x*b.z,a.x*b.y-a.y*b.x};}
inline float dot3(Vec a,Vec b) {return a.x*b.x+a.y*b.y+a.z*b.z;}
inline Vec normalized(Vec v) {return v*(1/std::sqrt(std::max(1e-12f,dot3(v,v))));}
inline float sat(float t) {return std::clamp(t,0.f,1.f);}
inline Vec mix(Vec a,Vec b,float t) {return a+(b-a)*t;}
inline uint32_t rgb(Vec v) {
    auto byte=[](float f){return uint32_t(std::clamp(f,0.f,255.f));};
    return 0xff000000u|(byte(v.x)<<16)|(byte(v.y)<<8)|byte(v.z);
}
inline Vec unpack(uint32_t p){return {float((p>>16)&255),float((p>>8)&255),float(p&255)};}
using Matrix=std::array<float,16>;
inline Matrix compose(const Matrix& parent,const Matrix& local) {
    Matrix out{};
    for(int r=0;r<4;++r) for(int c=0;c<4;++c) for(int k=0;k<4;++k)
        out[r*4+c]+=parent[r*4+k]*local[k*4+c];
    return out;
}

// Resolve ancestors even when a transform-only node has no drawable mesh.
inline Matrix world_matrix(const J& nodes,const J& node,std::map<std::string,Matrix>& cache) {
    Matrix local=node.at("matrix").get<Matrix>();
    if(!node.contains("parent")||node.at("parent").is_null()) return local;
    const J* current=&node;
    std::vector<std::string> path;
    std::set<std::string> seen;
    Matrix parent={1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1};
    while(current->contains("parent")&&!current->at("parent").is_null()) {
        const auto key=current->at("parent").get<std::string>();
        if(auto it=cache.find(key);it!=cache.end()) {parent=it->second;break;}
        if(!seen.insert(key).second||!nodes.contains(key))
            throw Error("INVALID_ARGUMENT","Invalid scene hierarchy",{{"parent",key}});
        current=&nodes.at(key);
        path.push_back(key);
    }
    for(auto i=path.rbegin();i!=path.rend();++i) {
        parent=compose(parent,nodes.at(*i).at("matrix").get<Matrix>());
        cache[*i]=parent;
    }
    return compose(parent,local);
}
struct View {
    uint32_t* image;
    int w,h;
    float focal,near_z,far_z;
    Vec eye,forward,right,up,haze;
    float fog,day;
    Vec sky, sun;
    bool rain;
    Vec camera(Vec p) const {
        p=p-eye;
        return {dot3(p,right),dot3(p,up),dot3(p,forward)};
    }
    Vec screen(Vec p) const {
        const float inv=1.f/p.z;
        return {w*.5f+focal*p.x*inv,h*.5f-focal*p.y*inv,inv};
    }
    void glow(Vec pos,Vec tint,float radius,const float* z=nullptr) const {
        if(pos.z<=near_z) return;
        const auto v=screen(pos);
        if(v.x < -radius||v.x>=w+radius||v.y< -radius||v.y>=h+radius) return;
        if(z&&v.x>=0&&v.x<w&&v.y>=0&&v.y<h&&z[int(v.y)*w+int(v.x)]>1.f/std::max(.01f,pos.z-1.7f)) return;
        for(int y=std::max(0,int(v.y-radius));y<std::min(h,int(v.y+radius+1));++y)
            for(int x=std::max(0,int(v.x-radius));x<std::min(w,int(v.x+radius+1));++x) {
                float d=((y-v.y)*(y-v.y)+(x-v.x)*(x-v.x))/(radius*radius);
                if(d>=1) continue;
                auto& dst=image[y*w+x];
                dst=rgb(unpack(dst)+tint*((1-d)*(1-d)/(.12f+9*d)));
            }
    }
    uint32_t sky_pixel(int y) const {
        const float altitude=forward.z+(.5f*h-y)*up.z/focal;
        return rgb(mix(haze,sky,std::sqrt(sat(altitude*1.65f))));
    }
    void sunlight() const {
        if(!rain) glow(camera(eye+sun*100),{78,62,35},h*.32f);
    }
};
inline View make_view(uint32_t* pixels,int width,int height,const J& scene,const J& session) {
    const auto& camera=scene.at("camera");
    Vec eye=xyz(camera.at("origin_m")),front=normalized(xyz(camera.at("forward")));
    Vec right=normalized(cross3(front,xyz(camera.at("up")))),up=cross3(right,front);
    const float day=sat(session.value("daylight",1.f));
    const bool rain=session.value("weather","")=="rain";
    const float dusk=sat(1-std::abs(day-.56f)*3.f);
    Vec horizon=mix({47,66,105},{243,229,185},day);
    horizon=mix(horizon,{255,156,103},dusk);
    Vec sky=mix({8,19,53},{36,132,193},day);
    if(rain){horizon={155,179,187}; sky={52,76,106};}
    const float far_z=camera.value("far_m",1400.f);
    const Vec sun=normalized({.52f,-.41f,.12f+.35f*day});
    return {pixels,width,height,.5f*height/std::tan(camera.value("fov_y_rad",1.17f)*.5f),
              camera.value("near_m",.045f),far_z,eye,front,right,up,horizon,rain?.012f:.0038f,day,sky,sun,rain};
}
}
