#pragma once
#include "pipeline.hpp"
#include "material.hpp"
#include "shadow.hpp"
#include <algorithm>
#include <numbers>
#include <cmath>

namespace b3d::lighting {
using V=RGB;
constexpr double pi=std::numbers::pi;
inline V operator+(V a,V b){return {a[0]+b[0],a[1]+b[1],a[2]+b[2]};}
inline V operator-(V a,V b){return {a[0]-b[0],a[1]-b[1],a[2]-b[2]};}
inline V operator*(V a,V b){return {a[0]*b[0],a[1]*b[1],a[2]*b[2]};}
inline V operator*(V a,double b){return {a[0]*b,a[1]*b,a[2]*b};}
inline double dot(V a,V b){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];}
inline V cross(V a,V b){return {a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]};}
inline V unit(V a){double l=std::sqrt(dot(a,a));return l>0?a*(1/l):V{};}
inline V tangent(V n){return unit(cross(n,std::abs(n[2])<.95?V{0,0,1}:V{1,0,0}));}
inline V transform(const float* m,const float* v,double w){
    auto row=[&](int i){return double(m[i])*v[0]+double(m[i+1])*v[1]+double(m[i+2])*v[2]+w*m[i+3];};
    return {row(0),row(4),row(8)};
}
struct Ray {V o,d;};
struct Hit {size_t index;double distance,u,v;};
struct Triangle {
    uint32_t id;
    V p,e,f,n,t,b,uv,du,dv;
    V center() const{return p+(e+f)*(1./3);}
    V tex(Hit h) const{return uv+du*h.u+dv*h.v;}
};
struct Node {
    V lo{1e100,1e100,1e100},hi{-1e100,-1e100,-1e100};
    size_t first=0,end=0,child=0;
    bool intersects(Ray r,double near_m,double far_m) const{
        for(int i=0;i<3;++i){
            if(r.d[i]==0){if(r.o[i]<lo[i]||r.o[i]>hi[i])return false;continue;}
            auto a=(lo[i]-r.o[i])/r.d[i],b=(hi[i]-r.o[i])/r.d[i];
            near_m=std::max(near_m,std::min(a,b));
            far_m=std::min(far_m,std::max(a,b));
            if(near_m>far_m)return false;
        }
        return true;
    }
};
class Geometry {
    std::vector<Node> nodes;
    void build(size_t idx,size_t first,size_t end){
        Node node;
        for(size_t k=first;k<end;++k){
            auto& a=tris[k];
            for(auto p:{a.p,a.p+a.e,a.p+a.f})for(int i=0;i<3;++i){
                node.lo[i]=std::min(node.lo[i],p[i]-1e-10);
                node.hi[i]=std::max(node.hi[i],p[i]+1e-10);
            }
        }
        if(end-first<=6){node.first=first;node.end=end;}
        else{
            V ext=node.hi-node.lo;
            auto axis=std::max_element(ext.begin(),ext.end())-ext.begin();
            auto mid=(first+end)/2;
            std::nth_element(tris.begin()+first,tris.begin()+mid,tris.begin()+end,
                [axis](const Triangle& a,const Triangle& b){return a.center()[axis]<b.center()[axis];});
            node.child=nodes.size();
            nodes.resize(node.child+2);
            build(node.child,first,mid);
            build(node.child+1,mid,end);
        }
        nodes[idx]=node;
    }
    void query(size_t idx,Ray r,double lower,double upper,std::vector<Hit>& hits) const{
        auto& node=nodes[idx];
        if(!node.intersects(r,lower,upper))return;
        if(node.child){
            query(node.child,r,lower,upper,hits);
            query(node.child+1,r,lower,upper,hits);
            return;
        }
        for(size_t k=node.first;k<node.end;++k){
            auto& a=tris[k];
            V h=cross(r.d,a.f),s=r.o-a.p;
            double det=dot(a.e,h);
            if(std::abs(det)<1e-14)continue;
            double u=dot(s,h)/det;
            if(u<0||u>1)continue;
            V q=cross(s,a.e);
            double v=dot(r.d,q)/det;
            if(v<0||v+u>1)continue;
            double t=dot(a.f,q)/det;
            if(t>=lower&&t<=upper)hits.push_back({k,t,u,v});
        }
    }
public:
    std::vector<Triangle> tris;
    V eye,front,right,up;
    double near_m,far_m,sx,sy;
    bool perspective;
    explicit Geometry(const render::Scene& s){
        auto& c=s.camera;
        eye=c.at("origin_m").get<V>();front=c.at("forward").get<V>();
        right=c.at("right").get<V>();up=c.at("up").get<V>();
        near_m=c.at("near_m");far_m=c.at("far_m");
        perspective=c.contains("fov_y_rad");
        sy=perspective?std::tan(.5*c.at("fov_y_rad").get<double>()):.5*c.at("height_m").get<double>();
        sx=sy*c.at("aspect").get<double>();
        for(auto& draw:s.draws)for(unsigned j=0;j<draw.instance_count;++j){
            auto& obj=s.instances.at(draw.first_instance+j);
            for(size_t k=0;k<draw.index_count;k+=3){
                V p[3],uv[3];
                for(size_t i=0;i<3;++i){
                    auto& a=s.vertices.at(s.indices.at(draw.first_index+k+i));
                    p[i]=transform(obj.model,a.position,1)+eye;
                    uv[i]={a.uv[0],a.uv[1],0};
                }
                V e=p[1]-p[0],f=p[2]-p[0],n=unit(cross(e,f)),du=uv[1]-uv[0],dv=uv[2]-uv[0];
                if(dot(n,n)<.5)continue;
                double det=du[0]*dv[1]-du[1]*dv[0];
                V t=det==0?tangent(n):unit((e*dv[1]-f*du[1])*(1/det));
                V b=cross(n,t)*(det<0?-1.:1.);
                tris.push_back({obj.id,p[0],e,f,n,t,b,uv[0],du,dv});
                if(tris.size()>1500000)throw Error("RESOURCE_EXHAUSTED","Lighting BVH triangle limit exceeded");
            }
        }
        nodes.resize(1);
        build(0,0,tris.size());
    }
    Ray camera_ray(double x,double y) const{
        V offset=right*((2*x-1)*sx)+up*((1-2*y)*sy);
        return perspective?Ray{eye,front+offset}:Ray{eye+offset,front};
    }
    std::vector<Hit> trace(Ray r,double a,double b) const{
        std::vector<Hit> hits;
        query(0,r,a,b,hits);
        std::sort(hits.begin(),hits.end(),[&](Hit x,Hit y){
            return x.distance!=y.distance?x.distance<y.distance:tris[x.index].id<tris[y.index].id;
        });
        return hits;
    }
};
}
