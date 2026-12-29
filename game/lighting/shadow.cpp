#include "shadow.hpp"
#include <algorithm>
#include <cmath>
#include <limits>
#include <numbers>
#include <set>
#include <tuple>
#if defined(B3D_RENDER) && defined(_WIN32)
#include <bit>
#include "calibration_gpu.hpp"
#include "shadow_gpu_dxil.h"
#endif

namespace b3d::lighting {
namespace {
using V = std::array<double,3>;
constexpr V X{1,0,0}, Y{0,1,0}, Z{0,0,1};
constexpr int guard=2, minimum=64;
constexpr size_t mib=1048576;

void require(bool ok,const char* why) {
    if(!ok) throw Error("INVALID_ARGUMENT",why);
}
V operator+(V a,V b){return {a[0]+b[0],a[1]+b[1],a[2]+b[2]};}
V operator-(V a,V b){return {a[0]-b[0],a[1]-b[1],a[2]-b[2]};}
V operator*(V a,double b){return {a[0]*b,a[1]*b,a[2]*b};}
double dot(V a,V b){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];}
V cross(V a,V b){return {a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]};}
V unit(V a){
    double len=std::sqrt(dot(a,a));
    require(std::isfinite(len)&&len>0,"Invalid shadow direction");
    return a*(1/len);
}
struct Request {
    size_t index;
    std::string id, kind;
    int cascade, priority, wanted, actual;
    double projected;
    bool required;
    size_t bytes() const {
        size_t w=actual?actual+guard*2:0;
        return w*w*sizeof(float)*(kind=="point"?6:1);
    }
};
struct Plan {
    std::vector<Request> requests;
    J report;
    size_t bytes=0;
    Plan(const J& lights,const J& options) {
        require(lights.is_array()&&lights.size()<=4096,"Invalid shadow light list");
        auto limit=[&](const char* key,int value){
            double m=options.value(key,double(value));
            require(m>=0&&m<=value,"Invalid shadow or post budget");
            return size_t(m*mib);
        };
        size_t budget=limit("shadow_budget_mib",256), post=limit("post_budget_mib",128);
        std::set<std::string> seen;
        for(size_t i=0;i<lights.size();++i){
            auto& l=lights[i];
            auto kind=l.at("kind").get<std::string>();
            bool sun=kind=="directional";
            bool supported=sun||kind=="spot"||kind=="point";
            if(!l.value("shadow",supported)) continue;
            require(supported,"Unsupported shadow light");
            std::string id=l.value("id",std::to_string(i));
            require(seen.insert(id).second,"Duplicate shadow light id");
            auto r=l.value("shadow_resolution",sun?1024:kind=="spot"?512:256);
            require(r>=minimum&&r<=8192&&(r&(r-1))==0,"Invalid shadow resolution");
            for(int n=0;n<(sun?4:1);++n){
                Request q{i,id,kind,sun?n:-1,l.value("priority",0),r,r,
                          l.value("projected_size",double(r)),l.value("required_shadow",sun)};
                require(std::isfinite(q.projected)&&q.projected>=0,"Invalid projected size");
                requests.push_back(q);
                bytes+=q.bytes();
            }
        }
        // 先遠級聯，再依優先權、投影與 ID 排序。六面永遠以同一解析度分配。
        std::sort(requests.begin(),requests.end(),[](const Request& a,const Request& b){
            return std::tuple{-a.cascade,a.priority,a.projected,a.id}
                 < std::tuple{-b.cascade,b.priority,b.projected,b.id};
        });
        J changes=J::array(), entries=J::array();
        auto change=[&](Request& q,int r,const char* reason){
            changes.push_back({{"id",q.id},{"cascade",q.cascade},{"from",q.actual},{"to",r},{"reason",reason}});
            bytes-=q.bytes();
            q.actual=r;
            bytes+=q.bytes();
        };
        for(auto& q:requests){
            if(q.cascade<=0&&q.required) continue;
            while(bytes>budget&&q.actual>minimum)
                change(q,q.actual/2,q.cascade>0?"far_cascade":"secondary_resolution");
        }
        if(options.value("allow_drop_shadows",false))
            for(auto& q:requests)
                if(bytes>budget&&!q.required&&q.cascade<0) change(q,0,"secondary_shadow_removed");
        for(auto& q:requests)
            entries.push_back({{"id",q.id},{"cascade",q.cascade},{"requested",q.wanted},
                {"actual",q.actual},{"required",q.required},{"bytes",q.bytes()}});
        auto batch=options.value("batch_bytes",int64_t(0));
        auto bloom=options.value("bloom_bytes",int64_t(0));
        require(batch>=0&&bloom>=0,"Negative post allocation");
        size_t actual=size_t(bloom);
        if(size_t(batch)+actual>post&&actual&&options.value("allow_drop_bloom",false)){
            changes.push_back({{"id","bloom"},{"from",bloom},{"to",0},{"reason","post_budget"}});
            actual=0;
        }
        report={{"shadow_budget_bytes",budget},{"shadow_bytes",bytes},{"guard_texels",guard},
                {"post_budget_bytes",post},{"batch_bytes",batch},{"bloom_requested",bloom},{"bloom_actual",actual},
                {"allocations",entries},{"changes",changes},{"degraded",!changes.empty()}};
        if(bytes>budget||size_t(batch)+actual>post)
            throw Error("RESOURCE_EXHAUSTED","Shadow or post budget cannot fit mandatory resources",report);
    }
};

struct Vertex {
    V p;
    double u,v;
};
struct Page {
    int size;
    size_t offset;
    V eye,axis,right,up;
    double extent; // 正交半寬或透視半角的 tangent
    bool perspective;
    double split=0, fade=0;

    int stride() const {return size+2*guard;}
    size_t at(int x,int y) const {return offset+size_t(y+guard)*stride()+size_t(x+guard);}
    V local(V p) const {
        V d=p-eye;
        return {dot(d,right),dot(d,up),dot(d,axis)};
    }
    V project(V p) const {
        double s=.5*size/extent/(perspective?p[2]:1);
        return {p[0]*s+.5*size,p[1]*s+.5*size,p[2]};
    }
    void triangle(std::vector<float>& depth,uint32_t id,const ShadowMask& mask,
                  const Vertex& a,const Vertex& b,const Vertex& c) const {
        auto [ax,ay,az]=project(a.p);
        auto [bx,by,bz]=project(b.p);
        auto [cx,cy,cz]=project(c.p);
        double det=(bx-ax)*(cy-ay)-(cx-ax)*(by-ay);
        if(std::abs(det)<1e-14||!std::isfinite(det)) return;
        auto edge=[&](double p){return int(std::clamp(std::floor(p),-double(guard),double(size+guard-1)));};
        int x0=edge(std::min({ax,bx,cx})), x1=edge(std::max({ax,bx,cx}));
        int y0=edge(std::min({ay,by,cy})), y1=edge(std::max({ay,by,cy}));
        for(int y=y0;y<=y1;++y) for(int x=x0;x<=x1;++x){
            double dx=x+.5-ax,dy=y+.5-ay;
            double wb=(dx*(cy-ay)-dy*(cx-ax))/det;
            double wc=(dy*(bx-ax)-dx*(by-ay))/det;
            double wa=1-wb-wc;
            if(std::min({wa,wb,wc})< -1e-10) continue;
            double z=wa*az+wb*bz+wc*cz;
            if(perspective){
                z=1/(wa/az+wb/bz+wc/cz);
                wa*=z/az;wb*=z/bz;wc*=z/cz;
            }
            auto& current=depth[at(x,y)];
            if(z>=current) continue;
            if(mask&&!mask(id,a.u*wa+b.u*wb+c.u*wc,a.v*wa+b.v*wb+c.v*wc)) continue;
            current=float(z);
        }
    }
    void draw(std::vector<float>& depth,uint32_t id,const ShadowMask& mask,std::array<Vertex,3> verts) const {
        for(auto& v:verts) v.p=local(v.p);
        if(!perspective){
            triangle(depth,id,mask,verts[0],verts[1],verts[2]);
            return;
        }
        // 先切近面，避免聚光源後方頂點反投影到圖集。
        constexpr double nearZ=1e-5;
        Vertex out[4]{};
        int n=0;
        Vertex prev=verts[2];
        for(auto& v:verts){
            if((prev.p[2]>=nearZ)!=(v.p[2]>=nearZ)){
                double t=(nearZ-prev.p[2])/(v.p[2]-prev.p[2]);
                out[n]={prev.p+(v.p-prev.p)*t,prev.u+(v.u-prev.u)*t,prev.v+(v.v-prev.v)*t};
                out[n++].p[2]=nearZ;
            }
            if(v.p[2]>=nearZ) out[n++]=v;
            prev=v;
        }
        for(int i=2;i<n;++i) triangle(depth,id,mask,out[0],out[i-1],out[i]);
    }
    double sample(const std::vector<float>& depth,V pos,V normal,bool hard,double& bias) const {
        V p=local(pos);
        if(perspective&&p[2]<1e-5) return 1;
        auto [x,y,z]=project(p);
        if(!(x>=0&&y>=0&&x<=size&&y<=size))return 1;
        const double footprint=2*extent*(perspective?z:1)/size;
        double cosine=std::clamp(std::abs(dot(normal,perspective?unit(pos-eye):axis)),.001,1.);
        double slope=std::sqrt(1-cosine*cosine)/cosine;
        double quant=std::max(1.,std::abs(z))*std::numeric_limits<float>::epsilon()*2;
        bias=std::min(.05,quant+footprint*std::min(2.,(hard?.71:1.6)*slope+.02));
        int radius=hard?0:1;
        int ix=std::min(int(x),size-1), iy=std::min(int(y),size-1);
        int visible=0;
        for(int j=-radius;j<=radius;++j) for(int i=-radius;i<=radius;++i)
            visible+=z-bias<=depth[at(ix+i,iy+j)];
        return double(visible)/(hard?1:9);
    }
};
template<class T>
std::string fingerprint(const std::vector<T>& v){
    if(v.empty())return sha256("");
    return sha256(std::string_view(reinterpret_cast<const char*>(v.data()),v.size()*sizeof(T)));
}
}

struct ShadowAtlas::Data {
    std::vector<std::vector<Page>> pages;
    std::vector<float> depth;
    bool hard;
    J info;
};
ShadowAtlas::ShadowAtlas(const render::Scene& scene,const J& lights,const J& options,ShadowMask mask) {
    Plan plan(lights,options);
    auto d=std::make_shared<Data>();
    d->pages.resize(lights.size());
    d->depth.assign(plan.bytes/sizeof(float),std::numeric_limits<float>::infinity());
    d->hard=options.value("hard_shadows",false);
    d->info=std::move(plan.report);
    d->info["projection"]="forward_depth_m";
    d->info["hard_shadows"]=d->hard;
    J projections=J::array();
    const auto& cam=scene.camera;
    V eye=cam.at("origin_m").get<V>(), forward=unit(cam.at("forward").get<V>());
    double near_m=cam.at("near_m"), far_m=cam.at("far_m"), aspect=cam.at("aspect");
    double fov=cam.value("fov_y_rad",0.);
    require(near_m>0&&far_m>near_m&&aspect>0,"Invalid shadow camera");
    size_t offset=0;
    for(auto& q:plan.requests){
        if(!q.actual) continue;
        auto& l=lights.at(q.index);
        auto add=[&](V origin,V axis,double extent,bool perspective,double split=0,double fade=0){
            axis=unit(axis);
            V right=unit(cross(axis,std::abs(axis[2])>.95?Y:Z)), up=cross(right,axis);
            if(!perspective){
                double pitch=2*extent/q.actual;
                for(auto dir:{right,up}){
                    double x=dot(origin,dir);
                    origin=origin+dir*(std::round(x/pitch)*pitch-x);
                }
            }
            auto& page=d->pages[q.index].emplace_back(q.actual,offset,origin,axis,right,up,extent,perspective,split,fade);
            projections.push_back({{"id",q.id},{"cascade",q.cascade},{"axis",axis},{"origin_m",origin},
                {"split_m",split},{"overlap_m",fade},{"half_extent",extent},{"offset_bytes",offset*sizeof(float)}});
            offset+=size_t(page.stride())*page.stride();
        };
        if(q.kind=="directional"){
            auto boundary=[&](int k){
                return fov?near_m*std::pow(far_m/near_m,k*.25):near_m+(far_m-near_m)*k*.25;
            };
            int k=q.cascade;
            double lo=boundary(k), hi=boundary(k+1);
            double fade=(hi-lo)*.1;
            if(k)lo-=(lo-boundary(k-1))*.1;
            double h=fov?hi*std::tan(fov*.5):cam.at("height_m").get<double>()*.5;
            double radius=std::hypot(h*aspect,h,(hi-lo)*.5);
            add(eye+forward*((lo+hi)*.5),l.at("direction").get<V>(),radius*(1+4./q.actual),false,hi,fade);
        } else {
            V pos=l.at("position").get<V>();
            if(q.kind=="point"){
                for(auto v:{X,Y,Z,X*(-1),Y*(-1),Z*(-1)})add(pos,v,1,true);
            }else{
                double angle=l.value("outer_deg",45.);
                require(angle>0&&angle<90,"Shadowed spot outer_deg must be between 0 and 90");
                add(pos,l.at("direction").get<V>(),std::tan(angle*std::numbers::pi/180),true);
            }
        }
    }
    for(auto& group:d->pages){
        if(group.empty())continue;
        if(!group.front().perspective)
            std::sort(group.begin(),group.end(),[](auto& a,auto& b){return a.split<b.split;});
    }
    for(auto& draw:scene.draws){
        require(size_t(draw.first_instance)+draw.instance_count<=scene.instances.size()
                &&size_t(draw.first_index)+draw.index_count<=scene.indices.size()&&draw.index_count%3==0,
                "Invalid caster range");
        for(uint32_t i=0;i<draw.instance_count;++i){
            auto& instance=scene.instances[draw.first_instance+i];
            for(uint32_t j=0;j<draw.index_count;j+=3){
                std::array<Vertex,3> tri;
                for(uint32_t v=0;v<3;++v){
                    auto& source=scene.vertices.at(scene.indices[draw.first_index+j+v]);
                    auto row=[&](const float* m){
                        return double(m[0])*source.position[0]+double(m[1])*source.position[1]+
                               double(m[2])*source.position[2]+m[3];
                    };
                    auto m=instance.model;
                    tri[v]={eye+V{row(m),row(m+4),row(m+8)},source.uv[0],source.uv[1]};
                }
                for(auto& group:d->pages)for(auto& page:group)
                    page.draw(d->depth,instance.id,mask,tri);
            }
        }
    }
    // 逐快照重建。摘要包括移除圖元、燈、相機、遮罩與材質版本的變動。
    d->info["cache_key"]=sha256(J::array({"shadow.v1",lights,projections,cam,
        options.value("material_digest",""),scene.asset_digest,fingerprint(scene.vertices),
        fingerprint(scene.indices),fingerprint(scene.draws),fingerprint(scene.instances),
        fingerprint(scene.rgba),fingerprint(d->depth),d->info["allocations"]}).dump());
    d->info["projections"]=std::move(projections);
    data=std::move(d);
}
const J& ShadowAtlas::report() const{return data->info;}
double ShadowAtlas::visibility(size_t index,V pos,V normal,double depth_m,double* bias_m) const {
    auto& pages=data->pages.at(index);
    double bias=0;
    if(bias_m)*bias_m=0;
    if(pages.empty())return 1;
    const Page* page=&pages[0];
    const Page* next=nullptr;
    if(page->perspective){
        for(auto& p:pages)
            if(dot(p.axis,pos-p.eye)>dot(page->axis,pos-page->eye))page=&p;
    }else{
        size_t k=0;
        while(k+1<pages.size()&&depth_m>pages[k].split)++k;
        page=&pages[k];
        if(k+1<pages.size()&&depth_m>page->split-page->fade)next=&pages[k+1];
    }
    double result=page->sample(data->depth,pos,normal,data->hard,bias);
    if(next){
        double b=0;
        double v=next->sample(data->depth,pos,normal,data->hard,b);
        double t=std::clamp(1-(page->split-depth_m)/page->fade,0.,1.);
        result+=(v-result)*t;
        bias+=(b-bias)*t;
    }
    if(bias_m)*bias_m=bias;
    return result;
}
// The same projected atlas is used on both paths. No CPU visibility bits or
// expected silhouettes are uploaded for the D3D12 comparison.
class ShadowProbe {
    using F4=std::array<float,4>;
    std::vector<F4> samples;
#if defined(B3D_RENDER) && defined(_WIN32)
    std::unique_ptr<CalibrationGpu> gpu;
#endif
public:
    ShadowProbe(bool enabled,const std::string& adapter,bool debug) {
        if(!enabled)return;
#if defined(B3D_RENDER) && defined(_WIN32)
        gpu=std::make_unique<CalibrationGpu>(shadow_gpu_dxil,sizeof(shadow_gpu_dxil),adapter,debug);
        samples.resize(256*256+33+2);
#else
        (void)adapter;(void)debug;
        throw Error("CAPABILITY_UNAVAILABLE","D3D12 shadow calibration requires the Windows render module");
#endif
    }
    bool active()const{return !samples.empty();}
    J diagnostics() {
#if defined(B3D_RENDER) && defined(_WIN32)
        if(gpu)return gpu->diagnostics_json();
#endif
        return nullptr;
    }
    double value(size_t i)const{return samples.at(i)[0];}
    J read(const ShadowAtlas& atlas,double z,double pitch){
#if defined(B3D_RENDER) && defined(_WIN32)
        if(!gpu)return nullptr;
        const auto& d=*atlas.data;
        const auto& group=d.pages.at(0);
        require(d.hard&&group.size()==4,"Expected four hard directional shadow pages");
        struct GpuPage {F4 eyeSize,axisExtent,rightSplit,upFade;UINT offset;};
        static_assert(sizeof(GpuPage)==68);
        auto f4=[](V v,double w){return F4{float(v[0]),float(v[1]),float(v[2]),float(w)};};
        GpuPage pages[4]{};
        for(size_t i=0;i<group.size();++i){
            const auto& p=group[i];
            require(!p.perspective,"Expected directional calibration");
            pages[i]={f4(p.eye,p.size),f4(p.axis,p.extent),f4(p.right,p.split),f4(p.up,p.fade),UINT(p.offset)};
        }
        gpu->dispatch(pages,sizeof(pages),d.depth.data(),d.depth.size()*sizeof(float),
                      samples.data(),samples.size()*sizeof(F4),UINT((samples.size()+63)/64),
                      {UINT(samples.size()),std::bit_cast<UINT>(float(z)),std::bit_cast<UINT>(float(pitch)),UINT(guard)});
        size_t k=0;
        while(k+1<group.size()&&z>group[k].split)++k;
        double fade=k==3?0:std::clamp(1-(group[k].split-z)/group[k].fade,0.,1.);
        for(auto& s:samples)
            if(!(s[3]==1&&s[0]>=0&&s[0]<=1&&s[1]==float(k)&&std::abs(s[2]-fade)<1e-5))
                throw Error("EXECUTION_FAILED","Invalid shadow visibility or cascade readback");
        return {{"cascade",k},{"blend",samples.front()[2]},{"readback_sha256",fingerprint(samples)},
                {"depth_sha256",fingerprint(d.depth)}};
#else
        (void)atlas;(void)z;(void)pitch;
        return nullptr;
#endif
    }
};
namespace {
render::Scene fixture(double distance) {
    render::Scene scene;
    scene.camera={{"origin_m",{0.,0.,distance}},{"forward",{0,0,-1}},{"aspect",1.},
                  {"near_m",1.},{"far_m",17.},{"height_m",4.}};
    auto object=[&](uint32_t id){
        render::Instance obj{};
        obj.id=id;
        obj.model[0]=obj.model[5]=obj.model[10]=obj.model[15]=1;
        obj.model[11]=-float(distance);
        scene.draws.push_back({uint32_t(scene.indices.size()),0,uint32_t(scene.instances.size()),1});
        scene.instances.push_back(obj);
    };
    auto quad=[&](V o,V u,V v){
        auto first=uint32_t(scene.vertices.size());
        for(uint32_t k=0;k<4;++k){
            double s=k%2,t=k/2;
            auto p=o+u*s+v*t;
            scene.vertices.push_back({{float(p[0]),float(p[1]),float(p[2])},{},{float(s),float(t)}});
        }
        for(auto idx:{0,1,2,1,3,2})scene.indices.push_back(first+idx);
        scene.draws.back().index_count+=6;
    };
    object(1); // 一公尺立方體
    V lo{-1.5,-1.5,0};
    for(double side:{0.,1.}){
        quad(lo+X*side,Y,Z);
        quad(lo+Y*side,X,Z);
        quad(lo+Z*side,X,Y);
    }
    object(2); // 與地面相接、斜率為八的斜板
    quad({.25,-1.5,0},{.5,0,4},Y);
    object(3); // 週期遮罩
    quad({-1.5,.5,1},X*3,Y);
    return scene;
}
J calibration_grid(ShadowProbe& probe){
    J lights=J::array({{{"id","sun"},{"kind","directional"},{"direction",{0,0,-1}},{"shadow_resolution",512}}});
    J options={{"hard_shadows",true},{"material_digest","rail.v1"}};
    ShadowMask mask=[](uint32_t id,double u,double){return id!=3||int(std::floor(u*12))%2==0;};
    J rows=J::array(), errors=J::array();
    int count=0, correct=0, raw_errors=0;
    bool per_sweep=true;
    double gap=0;
    std::vector<std::string> map(32,std::string(32,'.'));
    for(double split:{5.,9.,13.}) for(double delta:{-.5,-.2,0.,.2}){
        double z=split+delta;
        ShadowAtlas atlas(fixture(z),lights,options,mask);
        double pitch=0;
        for(auto& p:atlas.report().at("projections"))
            pitch=std::max(pitch,p["half_extent"].get<double>()*2/512);
        J reading=probe.read(atlas,z,pitch);
        int valid=0,wrong=0;
        double contact=0;
        for(int y=0;y<256;++y) for(int x=0;x<256;++x){
            double px=(x+.5)/64.-2, py=(y+.5)/64.-2;
            // 各矩形的有號 L∞ 距離；負值在輪廓內。
            auto rect=[&](double a,double b,double c,double e){
                return std::max({a-px,px-b,c-py,py-e});
            };
            double edge=std::min(rect(-1.5,-.5,-1.5,-.5),rect(.25,.75,-1.5,-.5));
            for(int bar=0;bar<6;++bar)
                edge=std::min(edge,rect(-1.5+.5*bar,-1.25+.5*bar,.5,1.5));
            auto visible=probe.active()?probe.value(y*256+x):atlas.visibility(0,{px,py,0},Z,z);
            bool bad=(visible<.5)!=(edge<0);
            bool excluded=std::abs(edge)<=2*pitch;
            if(bad){
                ++raw_errors;
                char& cell=map[31-y/8][x/8];
                if(!excluded||cell=='.')cell=excluded?'e':'X';
            }
            if(!excluded){
                ++valid;
                if(bad){
                    ++wrong;
                    if(errors.size()<32)errors.push_back({px,py,z});
                }
            }
        }
        for(int k=0;k<=32;++k){
            contact=k/8.;
            auto visible=probe.active()?probe.value(65536+k):atlas.visibility(0,{.25+contact*pitch,-1,0},Z,z);
            if(visible<.5)break;
        }
        gap=std::max(gap,contact);
        count+=valid;
        correct+=valid-wrong;
        rows.push_back({{"depth_m",z},{"texel_m_max",pitch},{"valid",valid},{"misclassified",wrong},
                        {"contact_gap_texels",contact}});
        if(probe.active())rows.back()["gpu"]=reading;
        per_sweep=per_sweep&&valid>0&&wrong*1000<=valid;
    }
    auto scene=fixture(5);
    J local=J::array({{{"id","point"},{"kind","point"},{"position",{-1,-1,3}}},
                      {{"id","spot"},{"kind","spot"},{"position",{-1,-1,3}},{"direction",{0,0,-1}}}});
    ShadowAtlas local_atlas(scene,local,options,mask);
    J local_samples=J::array();
    bool local_ok=local_atlas.report()["projections"].size()==7;
    for(size_t i=0;i<2;++i){
        double blocked=local_atlas.visibility(i,{-1,-1,0},Z,5);
        double lit=local_atlas.visibility(i,{-2.25,-1,0},Z,5);
        local_samples.push_back({{"id",local[i]["id"]},{"blocked",blocked},{"lit",lit}});
        local_ok=local_ok&&blocked==0&&lit==1;
    }
    ShadowAtlas before(scene,lights,options,mask);
    scene.instances.front().model[3]=2;
    ShadowAtlas moved(scene,lights,options,mask);
    scene.draws.erase(scene.draws.begin());
    ShadowAtlas removed(scene,lights,options,mask);
    J invalidation=J::array();
    for(auto a:{&before,&moved,&removed}){
        auto reading=probe.read(*a,5,0);
        invalidation.push_back({{"key",a->report()["cache_key"]},
                                {"left",probe.active()?probe.value(65569):a->visibility(0,{-1,-1,0},Z,5)},
                                {"right",probe.active()?probe.value(65570):a->visibility(0,{1,-1,0},Z,5)}});
        if(probe.active())invalidation.back()["gpu"]=reading;
    }
    bool changed=invalidation[0]["key"]!=invalidation[1]["key"]&&invalidation[1]["key"]!=invalidation[2]["key"]
        &&invalidation[0]["left"]==0&&invalidation[1]["left"]==1&&invalidation[1]["right"]==0&&invalidation[2]["right"]==1;
    double rate=count?double(count-correct)/count:1.;
    return {{"passed",local_ok&&changed&&gap<=2&&rate<=.001&&per_sweep},{"samples",count},{"error_rate",rate},{"raw_errors",raw_errors},
            {"directional_backend",probe.active()?"d3d12":"cpu_reference"},{"gpu",probe.diagnostics()},
            {"atlas_backend","cpu_reference"},{"local_backend","cpu_reference"},
            {"local_samples",local_samples},
            {"max_contact_gap_texels",gap},{"sweep",rows},{"error_map",map},{"failure_points",errors},
            {"invalidation",invalidation},{"shadow_invalidated",changed}};
}
J calibration_budget(){
    J lights=J::array({{{"id","sun"},{"kind","directional"}},{{"id","beacon"},{"kind","spot"},{"priority",1}}});
    for(int i=0;i<32;++i)
        lights.push_back({{"id","local"+std::to_string(i)},{"kind","point"},{"shadow",i<4}});
    J reduced={{"shadow_budget_mib",4.2},{"allow_drop_shadows",true},{"post_budget_mib",2},
               {"batch_bytes",mib},{"bloom_bytes",2*mib},{"allow_drop_bloom",true}};
    auto full=Plan(lights,J::object()).report;
    auto reducedBudget=Plan(lights,reduced).report;
    int stage=0;
    bool ordered=true;
    for(auto& change:reducedBudget.at("changes")){
        auto reason=change.at("reason").get<std::string>();
        int now=reason=="far_cascade"?1:reason=="secondary_resolution"?2:reason=="secondary_shadow_removed"?3:4;
        if(now<stage||now>stage+1)ordered=false;
        stage=now;
    }
    auto rejected=[&](const J& opts){
        try{Plan trial(lights,opts);}
        catch(const Error& e){return e.code=="RESOURCE_EXHAUSTED";}
        return false;
    };
    bool shadow=rejected({{"shadow_budget_mib",1},{"allow_drop_shadows",true}});
    bool post=rejected({{"post_budget_mib",1},{"batch_bytes",2*mib},{"allow_drop_bloom",true}});
    bool locked=rejected({{"shadow_budget_mib",4.2}});
    return {{"passed",!full.at("degraded").get<bool>()&&ordered&&stage==4&&shadow&&post&&locked},
        {"fixed",full},{"reduced",reducedBudget},{"required_rejected",shadow},{"batch_rejected",post},{"drop_refused",locked}};
}
}
J calibrate_shadows(bool gpu,const std::string& adapter,bool debug){
    ShadowProbe probe(gpu,adapter,debug);
    return {{"A03",calibration_grid(probe)},{"A05_budget",calibration_budget()}};
}


}
