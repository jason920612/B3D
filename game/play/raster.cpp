#include "raster.hpp"
#include "view.hpp"
#include "../render/preview_lights.hpp"
namespace b3d::play {
namespace {
using namespace view;
struct SoftwareView : View {
    std::vector<float>& z;
    render::Constants lights{};
    Vec surfaceNormal{},gammaBase{},ambient{};
    float linearShade=0;
    Vec illuminate(int x,int y,float invDepth) const {
        // 反投影至相機相對世界座標，與 HLSL 使用相同的距離和表面側別。
        Vec p=(forward+right*((x+.5f-w*.5f)/focal)+up*((h*.5f-y-.5f)/focal))*(1.f/invDepth);
        Vec e{};
        for(int i=0;i<4&&lights.lampPosition[i][3]>0;++i){
            const auto& lamp=lights.lampPosition[i];
            const auto& cd=lights.lampIntensity[i];
            Vec d=Vec{lamp[0],lamp[1],lamp[2]}-p;
            float r2=dot3(d,d);
            float cosine=sat(dot3(surfaceNormal,d)/std::sqrt(std::max(1e-20f,r2)));
            e=e+Vec{cd[0],cd[1],cd[2]}*(cosine/std::max(.01f,r2));
        }
        auto channel=[&](float base,float lux){
            return std::min(255.f,base*std::pow(linearShade+lux*(.125f/3.14159265359f),1.f/2.2f));
        };
        return Vec{channel(gammaBase.x,e.x),channel(gammaBase.y,e.y),channel(gammaBase.z,e.z)}+ambient;
    }
    void draw(Vec a,Vec b,Vec c,Vec paint,bool ocean,bool glowing) const {
        a=screen(a); b=screen(b); c=screen(c);
        const Vec u=b-a,v=c-a;
        const float det=u.x*v.y-u.y*v.x;
        if(std::abs(det)<.0001f) return;
        const int y0=std::max(0,int(std::ceil(std::min({a.y,b.y,c.y})-.5f)));
        const int y1=std::min(h,int(std::ceil(std::max({a.y,b.y,c.y})-.5f)));
        const float dx=(u.z*v.y-v.z*u.y)/det,dy=(v.z*u.x-u.z*v.x)/det;
        for(int y=y0;y<y1;++y) {
            float lo=float(w),hi=0;
            auto edge=[&](Vec p,Vec q) {
                if((p.y>y+.5f)==(q.y>y+.5f)) return;
                const float x=p.x+(q.x-p.x)*((y+.5f-p.y)/(q.y-p.y));
                lo=std::min(lo,x); hi=std::max(hi,x);
            };
            edge(a,b); edge(b,c); edge(c,a);
            int x0=std::max(0,int(std::ceil(lo-.5f))),x1=std::min(w,int(std::ceil(hi-.5f)));
            float depth=a.z+dy*(y+.5f-a.y)+dx*(x0+.5f-a.x);
            float glint=0;
            if(ocean) glint=std::sin(y*1.713f+eye.x*.1f)*8.f;
            for(int x=x0,i=y*w+x0;x<x1;++x,++i,depth+=dx) {
                if(depth<=z[i]) continue;
                z[i]=depth;
                const float amount=(glowing?.18f:.88f)*fog/(fog+depth);
                auto col=(!glowing&&lights.lampPosition[0][3]>0)?illuminate(x,y,depth):paint;
                if(ocean) {
                    const auto noise=((uint32_t(x/17)*196314165u+uint32_t(y)*2654435761u)>>28);
                    col=col+Vec{.45f,.78f,1.f}*(glint+float(noise)*.85f);
                }
                image[i]=rgb(mix(col,haze,amount));
            }
        }
    }
    void triangle(Vec a,Vec b,Vec c,Vec paint,bool ocean,bool glowing) const {
        if(a.z<near_z&&b.z<near_z&&c.z<near_z) return;
        if(a.z>=near_z&&b.z>=near_z&&c.z>=near_z) {
            draw(a,b,c,paint,ocean,glowing);
            return;
        }
        // Clip in camera space before division, then triangulate the convex result.
        Vec polygon[4],prev=c;
        int count=0;
        for(Vec p:{a,b,c}) {
            if((prev.z>=near_z)!=(p.z>=near_z)) {
                auto cut=prev+(p-prev)*((near_z-prev.z)/(p.z-prev.z));
                cut.z=near_z;
                polygon[count++]=cut;
            }
            if(p.z>=near_z) polygon[count++]=p;
            prev=p;
        }
        for(int i=2;i<count;++i) draw(polygon[0],polygon[i-1],polygon[i],paint,ocean,glowing);
    }
};
}

void raster(uint32_t* pixels,int width,int height,const J& scene,const J& session) {
    if(!pixels||width<=0||height<=0) return;
    thread_local std::vector<float> z;
    SoftwareView view{make_view(pixels,width,height,scene,session),z};
    z.assign(size_t(width)*height,1.f/view.far_z);
    const auto eye=view.eye,sun=view.sun;
    if(scene.contains("lights"))render::preview_lights(view.lights,scene.at("lights"),{eye.x,eye.y,eye.z});
    const auto rain=view.rain;
    for(int y=0;y<height;++y) std::fill_n(pixels+y*width,width,view.sky_pixel(y));
    view.sunlight();
    std::map<std::string,Vec> palette;
    for(const auto& [key,m]:scene.at("materials").items()) {
        if(!m.contains("base_color")||!m.at("base_color").is_array()||m.at("base_color").size()<3) continue;
        auto v=xyz(m.at("base_color"));
        auto gamma=[](float x){return 255.f*std::pow(sat(x),1.f/2.2f);};
        palette[key]={gamma(v.x),gamma(v.y),gamma(v.z)};
    }
    std::map<std::string,std::map<size_t,std::vector<Vec>>> meshes;
    for(const auto& [key,m]:scene.at("meshes").items()) {
        auto& parts=meshes[key];
        for(const auto& [slot,faces]:material_faces(m,key)) {
            auto& points=parts[slot];
            points.reserve(faces.size()*3);
            for(size_t i:faces)for(size_t j=0;j<3;++j)
                points.push_back(xyz(m.at("positions").at(m.at("indices").at(i+j).get<size_t>())));
        }
    }
    Vec lamp;
    std::map<std::string,Matrix> transforms;
    const auto& nodes=scene.at("nodes");
    for(const auto& [id,n]:nodes.items()) {
        if(!n.value("visible",true)||!n.contains("mesh")||!n.at("mesh").is_string()) continue;
        auto m=world_matrix(nodes,n,transforms);
        Vec center={m[3],m[7],m[11]};
        if(id=="Beacon_Lamp") lamp=view.camera(center);
        const bool ocean=id=="ocean";
        auto transform=[&](Vec p) {
            return center+Vec{m[0]*p.x+m[1]*p.y+m[2]*p.z,m[4]*p.x+m[5]*p.y+m[6]*p.z,m[8]*p.x+m[9]*p.y+m[10]*p.z};
        };
        for(const auto& [slot,mesh]:meshes.at(n.at("mesh").get<std::string>())) {
            auto key=material_key(n,id,slot);
            const auto paint=palette.contains(key)?palette.at(key):Vec{165,165,165};
            const bool glow=key.starts_with("glow/")||id=="fuse"||id.starts_with("rain/");
            for(size_t i=0;i+2<mesh.size();i+=3) {
                auto a=transform(mesh[i]),b=transform(mesh[i+1]),c=transform(mesh[i+2]);
                const Vec normal=cross3(b-a,c-a);
                if(dot3(normal,eye-a)<=0) continue;
                auto normal_unit=normalized(normal);
                const float light=glow?1.13f:.77f+normal_unit.z*.16f+sat(dot3(normal_unit,sun))*(rain?.19f:.4f);
                Vec shaded=paint*light;
                if(!glow) shaded=shaded+Vec{2,6,13}*(1-sat(dot3(normal_unit,sun)));
                if(!glow&&view.lights.lampPosition[0][3]>0){
                    view.surfaceNormal=normal_unit;
                    view.gammaBase=paint;
                    view.ambient=Vec{2,6,13}*(1-sat(dot3(normal_unit,sun)));
                    view.linearShade=std::pow(light,2.2f);
                }
                view.triangle(view.camera(a),view.camera(b),view.camera(c),shaded,ocean,glow);
            }
        }
    }
    if(session.value("beacon",false)&&lamp.z>0)
        view.glow(lamp,{110,78,26},std::clamp(view.focal*4.f/lamp.z,18.f,.4f*height+18),z.data());
}
}
