#include "advanced/temporal.hpp"
#include "advanced/trace.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <limits>
#include <map>
#include <numbers>
#include <vector>

namespace b3d::advanced {
namespace {
using std::numbers::pi;
V add(V a, V b){ return {a[0]+b[0],a[1]+b[1],a[2]+b[2]}; }
V sub(V a, V b){ return {a[0]-b[0],a[1]-b[1],a[2]-b[2]}; }
V mul(V a, V b){ return {a[0]*b[0],a[1]*b[1],a[2]*b[2]}; }
V scale(V a,double s){ return {a[0]*s,a[1]*s,a[2]*s}; }
V mix(V a,V b,double t){ return add(scale(a,1-t),scale(b,t)); }
V cross(V a,V b){ return {a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]}; }
double dot(V a,V b){ return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]; }
double length(V a){ return std::sqrt(dot(a,a)); }
V unit(V a){
    double d=length(a);
    if(!std::isfinite(d)||d<1e-14) throw Error("INVALID_ARGUMENT","Invalid view direction");
    return scale(a,1/d);
}
double halton(uint64_t index,unsigned base){
    double r=0, f=1;
    for(; index; index/=base){ f/=base; r+=f*double(index%base); }
    return r;
}
uint64_t next_seed(uint64_t& seed){
    seed+=0x9e3779b97f4a7c15ULL;
    auto x=seed;
    x=(x^(x>>30))*0xbf58476d1ce4e5b9ULL;
    x=(x^(x>>27))*0x94d049bb133111ebULL;
    return x^(x>>31);
}
double uniform(uint64_t& s){ return double(next_seed(s)>>11)*0x1p-53; }
struct Lens {
    V eye{},f{},r{},u{};
    double sx=0,sy=0,jx=0,jy=0;
    int w=0,h=0;
    bool ortho=false;
    double near_m=0,far_m=1e100;
    void set(const J& c,int width,int height){
        w=width; h=height;
        eye=c.at("position").get<V>();
        f=unit(sub(c.at("target").get<V>(),eye));
        r=unit(cross(f,c.value("up",V{0,0,1})));
        u=cross(r,f);
        double angle=c.value("fov_y_deg",60.);
        if(!(angle>0&&angle<180)) throw Error("INVALID_ARGUMENT","Invalid fov_y_deg");
        ortho=c.value("projection","perspective")=="orthographic";
        near_m=c.value("near_m",0.); far_m=c.value("far_m",1e100);
        sy=ortho?.5*c.at("height_m").get<double>():std::tan(angle*pi/360); sx=sy*w/h;
        if(!(sy>0&&far_m>near_m&&near_m>=0)) throw Error("INVALID_ARGUMENT","Invalid camera bounds");
    }
    V offset(double x,double y) const {
        return add(scale(r,(2*(x+jx)/w-1)*sx),scale(u,(1-2*(y+jy)/h)*sy));
    }
    V project(V p) const {
        V a=sub(p,eye);
        double z=dot(a,f);
        if(z<=1e-12) return {-1,-1,0};
        return {(1+dot(a,r)/((ortho?1:z)*sx))*w*.5,(1-dot(a,u)/((ortho?1:z)*sy))*h*.5,z};
    }
};
// 六個方向各自記錄 cosine convolution 和距離矩。
struct Axis {
    V light{};
    double m=0,m2=0,mass=0;
};
struct Probe {
    std::array<Axis,6> axis{};
    int age=0;
    bool valid=true;
};
struct Grid {
    V origin{};
    double step=1;
    int n=0;
    std::vector<Probe> data;
    V centre(int i) const {
        return add(origin,scale(V{double(i%n),double(i/n%n),double(i/n/n)},step));
    }
    V gather(const Trace& trace,V p,V normal,int& used) const {
        if(!n) return {};
        V local=scale(sub(p,origin),1/step);
        int start[3]{};
        for(int j=0;j<3;++j){
            if(!(local[j]>-1&&local[j]<n)) return {};
            start[j]=int(std::floor(local[j]));
        }
        V sum{};
        double total=0;
        for(int corner=0;corner<8;++corner){
            int x=start[0]+(corner&1),y=start[1]+((corner>>1)&1),z=start[2]+(corner>>2);
            if(x<0||y<0||z<0||x>=n||y>=n||z>=n) continue;
            int index=x+n*(y+n*z);
            const auto& probe=data[index];
            if(!probe.valid) continue;
            V c=centre(index), v=sub(p,c);
            double d=length(v);
            if(d<1e-9||dot(v,normal)>=0) continue;
            v=scale(v,1/d);
            double weight=(1-std::abs(local[0]-x))*(1-std::abs(local[1]-y))*(1-std::abs(local[2]-z));
            weight*=std::max(.05,-dot(v,normal));
            if(weight<=0) continue;
            V irradiance{};
            double m=0,m2=0;
            for(int j=0;j<3;++j){
                auto& a=probe.axis[2*j+(normal[j]<0)];
                irradiance=add(irradiance,scale(a.light,normal[j]*normal[j]));
                auto& b=probe.axis[2*j+(v[j]<0)];
                m+=b.m*v[j]*v[j]; m2+=b.m2*v[j]*v[j];
            }
            if(d>m){
                double variance=std::max(1e-8,m2-m*m);
                double chance=variance/(variance+(d-m)*(d-m));
                weight*=chance*chance;
            }
            // 插值端點由射線命中距離重建，可能落到本面另一側數個 ULP。
            // 僅對探針權重使用原線段的可表示內點，不改光學判定。
            double endpoint_error=32*std::numeric_limits<double>::epsilon()*
                std::max({d,std::abs(p[0]),std::abs(p[1]),std::abs(p[2])});
            if(weight<=1e-12||d<=endpoint_error||!trace.visible(c,sub(p,scale(v,endpoint_error)))) continue;
            sum=add(sum,scale(irradiance,weight)); total+=weight;
            ++used;
        }
        return total>0 ? scale(sum,1/total) : V{};
    }
};
using Grids=std::array<Grid,2>;
V incoming(const Trace& trace,const Grids& grids,V p,V normal,int& used){
    int fine_count=0;
    const auto& fine=grids[0];
    V light=fine.gather(trace,p,normal,fine_count);
    used+=fine_count;
    // Normalization in gather removes partial trilinear support beyond the
    // outer probe centres. Fade that border into visible coarser probes.
    double coverage=1;
    if(fine_count){
        for(double x:scale(sub(p,fine.origin),1/fine.step))
            coverage*=std::clamp(std::min(x+1,fine.n-x),0.,1.);
        if(coverage>=1) return light;
    }
    int coarse_count=0;
    V coarse=grids[1].gather(trace,p,normal,coarse_count);
    used+=coarse_count;
    if(!fine_count) return coarse;
    return coarse_count?mix(coarse,light,coverage):light;
}
V diffuse(const Surface& s){ return scale(s.albedo,1-s.metallic); }
V sky_direct(const Trace& trace,V sky,V point,const Surface& s,uint64_t& rng){
    if(dot(sky,sky)==0||s.metallic>=1) return {};
    V right=unit(cross(s.normal,std::abs(s.normal[2])<.9?V{0,0,1}:V{1,0,0}));
    V up=cross(right,s.normal);
    double t=2*pi*uniform(rng),r=std::sqrt(uniform(rng));
    V dir=add(scale(s.normal,std::sqrt(1-r*r)),
              add(scale(right,r*std::cos(t)),scale(up,r*std::sin(t))));
    for(int j=0;j<3;++j) if(s.normal[j]!=0)
        point[j]=std::nextafter(point[j],std::copysign(HUGE_VAL,s.normal[j]));
    return trace.surface(point,dir,next_seed(rng)).hit?V{}:mul(sky,diffuse(s));
}
void refresh(Grid& g,const Grid& old,const Grids& prior,const Trace& trace,
             uint64_t& rng,int rays,int& disabled,int& lookups,V sky){
    bool aligned=old.n==g.n&&old.step==g.step&&old.origin==g.origin;
    g.data.resize(g.n*g.n*g.n);
    for(int i=0;i<int(g.data.size());++i){
        auto& probe=g.data[i];
        V p=g.centre(i);
        double shift=uniform(rng), spin=uniform(rng);
        for(int k=0;k<rays;++k){
            double z=2*(k+shift)/rays-1, radius=std::sqrt(std::max(0.,1-z*z));
            double angle=2*pi*(spin+k*.618033988749895);
            V dir{radius*std::cos(angle),radius*std::sin(angle),z};
            auto s=trace.surface(p,dir,next_seed(rng));
            double dist=s.hit?std::min(s.distance,4*g.step):4*g.step;
            if(dist<1e-6*g.step) probe.valid=false;
            // 直達天空與首面自發光由直接取樣計入，探針只接續反射。
            V radiance{};
            if(s.hit) {
                V pos=add(p,scale(dir,s.distance));
                radiance=add(s.direct,mul(diffuse(s),incoming(trace,prior,pos,s.normal,lookups)));
                radiance=add(radiance,sky_direct(trace,sky,pos,s,rng));
            }
            for(int j=0;j<3;++j){
                auto& a=probe.axis[2*j+(dir[j]<0)];
                double w=std::abs(dir[j]), sharp=w*w*w*w;
                a.light=add(a.light,scale(radiance,4*w/rays));
                a.m+=sharp*dist; a.m2+=sharp*dist*dist; a.mass+=sharp;
            }
        }
        if(!probe.valid) ++disabled;
        auto* last=aligned&&old.data[i].valid?&old.data[i]:nullptr;
        // 早期將權重留給新近傳入的多次反射，避免第一世代長期壓低照度。
        probe.age=last?std::min(36,last->age+1):1;
        for(int j=0;j<6;++j){
            auto& a=probe.axis[j];
            if(a.mass>0){a.m/=a.mass;a.m2/=a.mass;}
            if(last){
                const auto& b=last->axis[j];
                double t=1./probe.age;
                a.light=mix(b.light,a.light,t);
                a.m=std::lerp(b.m,a.m,t);
                a.m2=std::lerp(b.m2,a.m2,t);
            }
        }
    }
}
struct Pixel {
    V color{},n{},position{};
    double depth=0,reactive=0;
    std::string entity,mirror;
    bool reflected=false;
    int primitive=-1,age=1;
};
struct Offset { V delta{}; bool valid=false; };
using Offsets=std::map<std::string,Offset>;
Offsets changes(const J& a,const J& b){
    // 僅在所有三角形均有一對一、同材質的平移對應時才沿用。
    Offsets out;
    if(a.size()!=b.size()) return out;
    for(size_t i=0;i<a.size();++i){
        auto& x=a[i];auto& y=b[i];
        auto id=y.at("entity_id").get<std::string>();
        V delta=sub(x.at("a").get<V>(),y.at("a").get<V>());
        auto& move=out.try_emplace(id,Offset{delta,true}).first->second;
        if(x.at("entity_id")!=y.at("entity_id")) return {};
        for(auto key:{"material","uv","primitive_id"})
            if(x.contains(key)!=y.contains(key)||(x.contains(key)&&x[key]!=y[key])) move.valid=false;
        for(auto key:{"a","b","c"})
            if(length(sub(move.delta,sub(x.at(key).get<V>(),y.at(key).get<V>())))>1e-9) move.valid=false;
    }
    return out;
}
Pixel shade(const Trace& trace,const Grids& probes,const Lens& lens,double x,double y,
            uint64_t rng,int reflections,int& cast,int& lookups,V sky){
    Pixel p;
    V off=lens.offset(x,y);
    V dir=lens.ortho?lens.f:unit(add(lens.f,off));
    V start_point=add(lens.ortho?add(lens.eye,off):lens.eye,scale(dir,lens.near_m/dot(dir,lens.f)));
    auto s=trace.surface(start_point,dir,next_seed(rng));
    double depth=lens.near_m+s.distance*dot(dir,lens.f);
    if(!s.hit||depth>lens.far_m){p.color=sky;return p;}
    p.depth=depth;
    p.position=add(start_point,scale(dir,s.distance));
    p.entity=s.entity; p.primitive=s.primitive;p.n=s.normal;
    p.color=add(s.emission,add(s.direct,mul(diffuse(s),incoming(trace,probes,p.position,p.n,lookups))));
    p.color=add(p.color,sky_direct(trace,sky,p.position,s,rng));
    if(s.metallic>0&&reflections>0){
        int count=std::max(1,int(std::ceil(reflections*(1-s.roughness))));
        V reflected=sub(dir,scale(p.n,2*dot(dir,p.n)));
        V right=unit(cross(reflected,std::abs(reflected[2])<.9?V{0,0,1}:V{1,0,0}));
        V up=cross(right,reflected);
        V avg{};
        for(int i=0;i<count;++i){
            double angle=2*pi*uniform(rng),radius=s.roughness*s.roughness*std::sqrt(uniform(rng));
            V out=unit(add(reflected,add(scale(right,radius*std::cos(angle)),scale(up,radius*std::sin(angle)))));
            if(dot(out,p.n)<=0) continue;
            V start=p.position;
            for(int j=0;j<3;++j) if(p.n[j]!=0)
                start[j]=std::nextafter(start[j],std::copysign(HUGE_VAL,p.n[j]));
            auto h=trace.surface(start,out,next_seed(rng)); ++cast;
            p.reflected=true;
            V color=sky;
            if(h.hit){
                if(i==0) p.mirror=h.entity;
                V point=add(start,scale(out,h.distance));
                // 粗糙金屬的首面發光已由直接 GGX 光源取樣估計。
                color=add(s.roughness==0?h.emission:V{},
                          add(h.direct,mul(diffuse(h),incoming(trace,probes,point,h.normal,lookups))));
                color=add(color,sky_direct(trace,sky,point,h,rng));
            }
            avg=add(avg,scale(color,1./count));
        }
        p.color=add(p.color,scale(mul(avg,s.albedo),s.metallic));
        p.reactive=s.roughness*.5;
    }
    return p;
}
V clip(const std::vector<Pixel>& now,const Lens& lens,int x,int y,V old){
    auto& centre=now[y*lens.w+x];
    V lo=centre.color,hi=centre.color,sum{},sq{};
    double count=0;
    for(int j=std::max(0,y-1);j<=std::min(y+1,lens.h-1);++j)
        for(int i=std::max(0,x-1);i<=std::min(x+1,lens.w-1);++i){
            auto& p=now[j*lens.w+i];
            if(p.entity!=centre.entity||dot(p.n,centre.n)<.9) continue;
            ++count;
            sum=add(sum,p.color);sq=add(sq,mul(p.color,p.color));
            for(int c=0;c<3;++c){
                lo[c]=std::min(lo[c],p.color[c]);hi[c]=std::max(hi[c],p.color[c]);
            }
        }
    if(count==0) return centre.color;
    for(int c=0;c<3;++c){
        double mean=sum[c]/count,sd=std::sqrt(std::max(0.,sq[c]/count-mean*mean));
        old[c]=std::clamp(std::clamp(old[c],mean-1.5*sd,mean+1.5*sd),lo[c],hi[c]);
    }
    return old;
}
}
struct Temporal::History {
    Lens lens;
    Grids grids;
    J key,triangles,render_origin;
    std::string light_key;
    int frame=-1;
    double multiplier=1;
    std::vector<Pixel> pixels;
};
Temporal::Temporal()=default;
Temporal::~Temporal()=default;
Temporal::Temporal(Temporal&&) noexcept=default;
Temporal& Temporal::operator=(Temporal&&) noexcept=default;
J Temporal::update(const J& scene,const J& params){
    auto next=std::make_unique<History>();
    const auto cfg=params.value("temporal",J::object());
    const auto pages=params.value("paging",J::object());
    bool fallback=pages.value("level",0)>=5;
    bool enabled=cfg.value("enabled",true)&&!fallback;
    int w=params.at("width").get<int>(),h=params.at("height").get<int>();
    int iw=cfg.value("input_width",w),ih=cfg.value("input_height",h);
    int f=params.value("frame_index",0);
    int budget=cfg.value("max_probes",256);
    int rays=cfg.value("probe_rays",32);
    int reflect=cfg.value("reflection_rays",1);
    double spacing=cfg.value("spacing_m",1.);
    auto grid=cfg.value("grid","fixed");
    double multiplier=cfg.value("exposure_multiplier",1.);
    if(iw<1||ih<1||iw>w||ih>h||int64_t(w)*h>16777216||f<0||budget<2||budget>32768||
       rays<1||rays>2048||reflect<0||reflect>64||!(multiplier>0&&multiplier<1e10)||
       !(spacing>1e-6&&spacing<1e10)||(grid!="fixed"&&grid!="follow"))
        throw Error("INVALID_ARGUMENT","Invalid temporal input or probe budget");
    rays=int(rays*std::clamp(pages.value("probe_scale",1.),0.,1.));
    reflect=fallback?0:int(reflect*std::clamp(pages.value("reflection_scale",1.),0.,1.));
    bool gi=!fallback&&rays>0&&cfg.value("gi",true);
    uint64_t seed=params.value("seed",uint64_t{0});
    uint64_t rng=seed+uint64_t(f)*0x9e3779b97f4a7c15ULL;
    auto& lens=next->lens;
    lens.set(scene.at("camera"),w,h);
    if(enabled&&cfg.value("jitter",true)){
        lens.jx=(halton(seed+f+1,2)-.5)*w/iw;
        lens.jy=(halton(seed+f+1,3)-.5)*h/ih;
    }
    next->key=J::array({w,h,iw,ih,lens.sy,lens.ortho,lens.near_m,lens.far_m,
                        enabled,gi,reflect,spacing,budget,rays,grid,seed,cfg.value("origin",V{})});
    for(auto id:{"world_id","instance_id","camera_id","view_id","page_generation","dev_generation"})
        next->key.push_back(params.contains(id)?params.at(id):J(nullptr));
    next->key.push_back(pages.value("generation",uint64_t{0}));
    next->key.push_back(pages.value("page_digest",""));
    next->triangles=scene.at("triangles");
    V sky{};
    if(scene.contains("lights")) for(auto& light:scene.at("lights")) if(light.at("kind")=="sky"){
        V c=light.value("color",V{1,1,1});
        double luminance=dot(c,V{.212639,.715169,.072192});
        if(luminance>0) sky=add(sky,scale(c,light.value("intensity",0.)/luminance));
    }
    std::map<std::string,double> reactive;
    for(auto& tri:next->triangles) if(tri.contains("material")){
        const auto& mat=tri.at("material");
        if(mat.value("opacity",1.)<1||mat.value("transmission",0.)>0||mat.value("particle",false))
            reactive[tri.value("entity_id","mesh")]=.9;
    }
    next->light_key=sha256(J::array({scene.value("lights",J::array()),scene.value("textures",J::array()),sky}).dump());
    next->frame=f;next->multiplier=multiplier;
    if(params.contains("render_origin")) next->render_origin=params.at("render_origin");
    std::string reset;
    if(params.value("cut",false)) reset="cut";
    else if(!previous) reset="initial";
    else if(previous->frame!=f-1) reset="discontinuity";
    else if(previous->render_origin!=next->render_origin) reset="origin_changed";
    else if(previous->key!=next->key) reset="generation_or_view";
    else if(previous->light_key!=next->light_key) reset="light_or_texture";
    bool same=reset.empty()&&previous->triangles==next->triangles;
    Offsets offsets;
    if(reset.empty()&&!same){
        offsets=changes(previous->triangles,next->triangles);
        if(gi||reflect||offsets.empty()) reset="scene_changed";
    }
    const Trace trace(scene);
    Grids empty;
    auto& prior=reset.empty()?previous->grids:empty;
    int disabled=0,lookups=0,cast=0,probes=0;
    J grids=J::array();
    if(gi){
        V anchor=grid=="follow"?lens.eye:cfg.value("origin",V{});
        for(int level=0;level<2;++level){
            auto& g=next->grids[level];
            g.step=spacing*(level?2:1);
            g.n=1;
            while(2*(g.n+1)*(g.n+1)*(g.n+1)<=budget) ++g.n;
            // Keep far-field transport anchored while the camera is inside
            // the coarse volume, reserving a full probe on each side.
            const auto origin=cfg.value("origin",V{});
            for(int i=0;i<3;++i){
                double cell=std::floor(anchor[i]/g.step);
                if(level&&grid=="follow"&&g.n>=4){
                    const double farCell=std::floor(origin[i]/g.step);
                    const double reserve=(g.n-3)*.5;
                    const double delta=anchor[i]/g.step-farCell;
                    cell=farCell+std::copysign(std::ceil(std::max(0.,std::abs(delta)-reserve)),delta);
                }
                g.origin[i]=(cell-g.n*.5+.5)*g.step;
            }
            refresh(g,prior[level],prior,trace,rng,rays,disabled,lookups,sky);
            probes+=int(g.data.size());
            grids.push_back({{"origin",g.origin},{"spacing_m",g.step},{"side",g.n}});
        }
    }
    std::vector<Pixel> raw(size_t(iw)*ih);
    for(int y=0;y<ih;++y) for(int x=0;x<iw;++x){
        auto& p=raw[y*iw+x];
        p=shade(trace,next->grids,lens,(x+.5)*w/iw,(y+.5)*h/ih,next_seed(rng),reflect,cast,lookups,sky);
        if(reactive.contains(p.entity)) p.reactive=std::max(p.reactive,reactive.at(p.entity));
    }
    auto& pixels=next->pixels;
    if(iw==w&&ih==h) pixels=std::move(raw);
    else {
        pixels.resize(size_t(w)*h);
        for(int y=0;y<h;++y) for(int x=0;x<w;++x){
            double u=(x+.5)*iw/w-.5,v=(y+.5)*ih/h-.5;
            auto& p=pixels[y*w+x];
            p=raw[int(v+.5)*iw+int(u+.5)];
            V sum{};double weight=0;
            for(int j=int(std::floor(v));j<=std::ceil(v);++j)
                for(int i=int(std::floor(u));i<=std::ceil(u);++i){
                    if(i<0||i>=iw||j<0||j>=ih) continue;
                    auto& s=raw[j*iw+i];
                    if(p.entity!=s.entity||dot(p.n,s.n)<.9||std::abs(p.depth-s.depth)>.05*p.depth) continue;
                    double t=(1-std::abs(i-u))*(1-std::abs(j-v));
                    sum=add(sum,scale(s.color,t)); weight+=t;
                }
            if(weight>0) p.color=scale(sum,1/weight);
        }
    }
    J result={{"status",scene.value("missing_cells",J::array()).empty()?"ok":"incomplete"},
              {"input_width",iw},{"input_height",ih},{"history_reset",reset},
              {"jitter_px",{lens.jx,lens.jy}},{"mode",fallback?"direct_only":"advanced"},
              {"grid",grid},{"grids",grids},{"probe_count",probes},{"disabled_probes",disabled},
              {"probe_rays",probes*rays},{"probe_lookups",lookups},{"reflection_rays",cast},
              {"exposure_multiplier",multiplier},{"scene_linear",true}};
    for(auto k:{"rgb","normal","depth","entity_id","primitive_id","motion_px","motion_valid",
                "history_weight","history_difference","reflection_entity","reflection_source","reactive_mask"})
        result[k]=J::array();
    std::vector<V> filtered(pixels.size());
    int reused=0;
    for(int y=0;y<h;++y) for(int x=0;x<w;++x){
        int i=y*w+x;
        auto& p=pixels[i];
        double mx=0,my=0,weight=0;
        bool valid=false;
        V color=p.color;
        if(enabled&&reset.empty()&&p.depth>0&&(same||(offsets.contains(p.entity)&&offsets.at(p.entity).valid))){
            auto& prev=previous->lens;
            V projected=prev.project(same?p.position:add(p.position,offsets.at(p.entity).delta));
            V current=lens.project(p.position);
            mx=projected[0]-current[0];my=projected[1]-current[1];
            double rx=x+.5+mx+lens.jx-prev.jx,ry=y+.5+my+lens.jy-prev.jy;
            if(projected[2]>0&&rx>=0&&rx<w&&ry>=0&&ry<h){
                auto& old=previous->pixels[int(ry)*w+int(rx)];
                valid=old.entity==p.entity&&old.primitive==p.primitive&&old.mirror==p.mirror&&
                      dot(old.n,p.n)>.97&&std::abs(old.depth-projected[2])<=.01*projected[2]+1e-6;
                if(valid){
                    V before=scale(old.color,1/previous->multiplier);
                    double contrast=length(sub(before,p.color))/(1e-6+length(before)+length(p.color));
                    p.reactive=std::max(p.reactive,contrast*contrast);
                    weight=std::min(.95,old.age/(old.age+1.))*(1-p.reactive);
                    p.age=std::min(32,old.age+1);
                    color=mix(p.color,clip(pixels,lens,x,y,before),weight);
                    if(weight>0) ++reused;
                }
            }
        }
        if(!std::isfinite(length(color))) throw Error("EXECUTION_FAILED","Nonfinite temporal radiance");
        filtered[i]=scale(color,multiplier);
        result["rgb"].push_back(color); result["depth"].push_back(p.depth);
        result["normal"].push_back(p.n); result["entity_id"].push_back(p.entity);
        result["primitive_id"].push_back(p.primitive);
        result["motion_px"].push_back({mx,my});result["motion_valid"].push_back(valid);
        result["history_weight"].push_back(weight);
        result["history_difference"].push_back(sub(color,p.color));
        result["reflection_entity"].push_back(p.mirror);
        result["reflection_source"].push_back(!p.mirror.empty()?"scene":p.reflected?"environment":"none");
        result["reactive_mask"].push_back(p.reactive);
    }
    for(size_t i=0;i<pixels.size();++i) pixels[i].color=filtered[i];
    result["reused_pixels"]=reused;
    previous=std::move(next);
    return result;
}
}
