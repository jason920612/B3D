#pragma once
#include "rays.hpp"
#include <map>

namespace b3d::lighting {
struct Light {
    std::string id,kind;
    V position,axis,color;
    double inner,outer,area=0;
    std::vector<V> samples;
    std::vector<V> map;
    int width=0,height=0;
    V radiance(V wi) const{
        if(map.empty())return color;
        double u=.5+std::atan2(wi[1],wi[0])/(2*pi);
        double v=std::acos(std::clamp(wi[2],-1.,1.))/pi;
        return color*map[size_t(std::min(int(v*height),height-1))*width+(int(u*width)%width)];
    }
    explicit Light(const J& l){
        id=l.at("id");kind=l.at("kind");
        position=l.value("position",V{});axis=unit(l.value("direction",V{0,0,-1}));
        color=photometry(l.at("color").get<V>(),l.at("intensity"),kind,l.at("unit").get<std::string>());
        inner=l.value("inner_deg",20.);outer=l.value("outer_deg",45.);
        if(l.contains("environment_map")){
            auto& env=l.at("environment_map");
            width=env.at("width");height=env.at("height");
            map=env.at("linear_rgb").get<std::vector<V>>();
            if(kind!="sky"||width<=0||height<=0||map.size()!=size_t(width)*height)
                throw Error("INVALID_ARGUMENT","Invalid equirectangular sky map");
            for(auto c:map)for(auto x:c)if(!(x>=0&&std::isfinite(x)))
                throw Error("INVALID_ARGUMENT","Invalid environment radiance");
        }
        if(kind=="disk"||kind=="rectangle"){
            auto u=tangent(axis),v=cross(axis,u);
            double w=l.value("width_m",1.),h=l.value("height_m",1.),r=l.value("radius_m",1.);
            area=kind=="disk"?pi*r*r:w*h;
            for(int i=0;i<64;++i){
                double a=(i+.5)/64,b=i*2.399963229728653;
                auto offset=kind=="disk"?(u*std::cos(b)+v*std::sin(b))*(r*std::sqrt(a)):
                    u*((((i%8)+.5)/8-.5)*w)+v*((((i/8)+.5)/8-.5)*h);
                samples.push_back(position+offset);
            }
        }else samples.push_back(position);
    }
};
struct Layer {
    Hit hit;
    Surface material;
    V point,normal,geom;
    uint32_t id;
};
struct Paint {
    V value{},normal{};
    double depth=0;
    uint32_t id=0;
    bool sky=true;
};
struct Pipeline {
    const render::Scene& scene;
    Geometry geo;
    std::vector<Light> lights;
    std::vector<const render::Instance*> objects;
    std::map<uint32_t,Material> bindings;
    std::map<uint32_t,std::string> names;
    std::unique_ptr<ShadowAtlas> atlas;
    std::map<size_t,V> baked;
    unsigned mip=0;
    bool bake=false;
    double seed_angle=0;
    Pipeline(const Path& root,const render::Scene& s,const J& list,J options):scene(s),geo(s),objects(s.mapping.size()+1){
        mip=options.value("mip",0u);
        seed_angle=options.value("seed",0u)*.61803398875;
        for(auto& l:list){
            lights.emplace_back(l);
        }
        auto mapping=options.value("bindings",J::object());
        for(auto& o:s.instances){
            objects.at(o.id)=&o;
            auto key=s.mapping.at(o.id-1).at("draw_key").get<std::string>();
            if(!mapping.contains(key)&&mapping.contains("*"))key="*";
            if(mapping.contains(key)){
                auto id=mapping.at(key).get<std::string>();
                names[o.id]=id;
                bindings.emplace(o.id,load_material(root,options.at("candidate").get<std::string>(),id));
            }
        }
        options["material_digest"]=sha256(J::array({mapping,options.value("candidate",""),mip}).dump());
        atlas=std::make_unique<ShadowAtlas>(s,list,options,[this](uint32_t id,double u,double v){
            auto a=surface(id,u,v);return a.covered&&!a.blend;
        });
    }
    Surface surface(uint32_t id,double u,double v) const{
        if(auto it=bindings.find(id);it!=bindings.end())return it->second.sample(u,v,mip);
        auto& obj=*objects.at(id);
        auto coord=[&](double x,float scale){
            return std::min(scene.texture_size-1,uint32_t((x-std::floor(x))*(scale>0?scale:1.f)*scene.texture_size));
        };
        size_t i=(size_t(obj.texture)*scene.texture_size+coord(v,obj.normal[7]))*scene.texture_size+coord(u,obj.normal[3]);
        Surface a;
        for(int c=0;c<3;++c){
            double x=scene.rgba.at(4*i+c)/255.;
            a.base_color[c]=std::clamp((x<.04045?x/12.92:std::pow((x+.055)/1.055,2.4))*obj.color[c],0.,1.);
        }
        return a;
    }
    std::optional<Layer> layer(Ray r,Hit h) const{
        auto& tri=geo.tris[h.index];
        V uv=tri.tex(h);
        auto m=surface(tri.id,uv[0],uv[1]);
        if(!m.covered)return {};
        V g=dot(tri.n,r.d)>0?tri.n*(-1):tri.n;
        V n=unit(tri.t*m.normal[0]+tri.b*m.normal[1]+g*m.normal[2]);
        if(dot(g,n)<=0||dot(n,r.d)>=0)n=g;
        return Layer{h,m,r.o+r.d*h.distance,n,g,tri.id};
    }
    bool blocked(Ray ray,double distance) const{
        for(auto h:geo.trace(ray,.00001,distance-.00001))
            if(auto a=layer(ray,h);a&&!a->material.blend)return true;
        return false;
    }
    V direct(const Layer& a,V wo,J* inspect=nullptr,bool skip_punctual=false) const{
        auto& m=a.material;
        V result{};
        for(size_t batch=0;batch<lights.size();batch+=32){
            for(size_t i=batch;i<std::min(batch+32,lights.size());++i){
                auto& l=lights[i];
                if(skip_punctual&&l.kind!="sky"&&l.area==0)continue;
                V lux{},out{};
                double bias=0,vis=1;
                if(l.kind=="sky"){
                    // 天空的直接路徑與額外一次表面反射分離。
                    V t=tangent(a.normal),b=cross(a.normal,t);
                    for(int k=0;k<16;++k){
                        double u=(k+.5)/16,phi=k*2.399963229728653;
                        V wi=(t*std::cos(phi)+b*std::sin(phi))*std::sqrt(u)+a.normal*std::sqrt(1-u);
                        if(dot(wi,a.geom)>0&&!blocked({a.point,wi},geo.far_m)){
                            V segment=l.radiance(wi)*(pi/16);
                            lux=lux+segment;
                            out=out+segment*bsdf(m,a.normal,wi,wo);
                        }else vis-=1./16;
                    }
                }else{
                    vis=atlas->visibility(i,a.point,a.geom,dot(a.point-geo.eye,geo.front),&bias);
                    if(l.area>0)vis=0;
                    for(auto pos:l.samples){
                        V d=pos-a.point;
                        V wi=l.kind=="directional"?l.axis*(-1):unit(d);
                        double distance=std::sqrt(dot(d,d));
                        if(!distance&&l.kind!="directional")throw Error("INVALID_ARGUMENT","Undefined zero light distance",{{"id",l.id}});
                        if(dot(wi,a.geom)<=0)continue;
                        double cosi=std::clamp(dot(a.normal,wi),0.,1.);
                        double factor=cosi;
                        if(l.area>0){
                            if(blocked({a.point,wi},distance))continue;
                            vis+=1./l.samples.size();
                            factor=area_factor(cosi,std::clamp(-dot(wi,l.axis),0.,1.),distance,l.area/l.samples.size());
                        }else{
                            if(l.kind!="directional")factor=irradiance_factor(cosi,distance);
                            if(l.kind=="spot")factor*=spot_factor(std::clamp(-dot(wi,l.axis),-1.,1.),l.inner,l.outer);
                            factor*=vis;
                        }
                        lux=lux+l.color*factor;
                        if(factor>0)out=out+l.color*bsdf(m,a.normal,wi,wo)*factor;
                    }
                }
                result=result+out;
                if(inspect)inspect->push_back({{"id",l.id},{"visibility",vis},{"bias_m",bias},{"lux",luminance(lux)},{"direct",out}});
            }
        }
        return result;
    }
    static V bsdf(const Surface& m,V n,V wi,V wo){
        return brdf(m.base_color,m.metallic,m.roughness,std::clamp(dot(n,wi),0.,1.),
                    std::clamp(dot(n,wo),0.,1.),std::clamp(dot(wi,wo),-1.,1.),m.ior);
    }
    // 一個三角形正反面各有獨立的光照 texel，僅計入額外一次表面散射。
    V bounce(const Layer& a){
        auto& t=geo.tris[a.hit.index];
        size_t index=2*a.hit.index+(dot(a.geom,t.n)<0?1:0);
        if(auto it=baked.find(index);it!=baked.end())return it->second;
        if(!bake)return {};
        V incoming{},x=tangent(a.geom),y=cross(a.geom,x);
        for(int i=0;i<8;++i){
            double u=(i+.5)/8,phi=i*2.399963229728653+seed_angle;
            Ray ray{t.center(),(x*std::cos(phi)+y*std::sin(phi))*std::sqrt(u)+a.geom*std::sqrt(1-u)};
            for(auto hit:geo.trace(ray,.00001,geo.far_m)){
                auto q=layer(ray,hit);
                if(!q||q->material.blend)continue;
                incoming=incoming+direct(*q,ray.d*(-1))*(1./8);
                break;
            }
        }
        baked.emplace(index,incoming);
        return incoming;
    }
    using Receiver=std::function<void(const Layer&,V,double)>;
    Paint sample(double x,double y,J* inspect=nullptr,const Receiver* gpu=nullptr){
        Ray r=geo.camera_ray(x,y);
        Paint p;
        for(auto& l:lights)if(l.kind=="sky")p.value=p.value+l.radiance(unit(r.d));
        std::vector<Layer> layers;
        double transmission=1;
        for(auto h:geo.trace(r,geo.near_m,geo.far_m)){
            auto a=layer(r,h);
            if(!a)continue;
            layers.push_back(*a);
            if(gpu){
                double alpha=a->material.blend?a->material.opacity:1.;
                (*gpu)(*a,unit(r.d)*(-1),transmission*alpha);
                transmission*=1-alpha;
            }
            if(!a->material.blend){p.id=a->id;p.normal=a->normal;p.depth=h.distance;p.sky=false;break;}
        }
        for(auto it=layers.rbegin();it!=layers.rend();++it){
            auto& a=*it;
            J list=J::array();
            V lit=direct(a,unit(r.d)*(-1),inspect?&list:nullptr,gpu!=nullptr);
            V indirect=bounce(a)*a.material.base_color*(1-a.material.metallic);
            double alpha=a.material.blend?a.material.opacity:1.;
            p.value=(a.material.emission+lit+indirect)*alpha+p.value*(1-alpha);
            if(inspect)inspect->push_back({{"id",a.id},{"position_m",a.point},{"lights",list},{"normal",a.normal},
                {"material",names.contains(a.id)?names.at(a.id):"source"},{"base_color",a.material.base_color},
                {"metallic",a.material.metallic},{"roughness",a.material.roughness},{"alpha",alpha},
                {"direct",lit},{"indirect",indirect},{"emission",a.material.emission}});
        }
        return p;
    }
};
}
