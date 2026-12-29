#pragma once
#include "api.hpp"
#include <array>
#include <cmath>
#include <vector>
#include <algorithm>
namespace b3d::physics {
inline constexpr double dt=1./60;
struct V {
    double x=0,y=0,z=0;
    double operator[](int i) const {return i==0?x:i==1?y:z;}
    double& operator[](int i) {return i==0?x:i==1?y:z;}
    V operator+(V b) const{return {x+b.x,y+b.y,z+b.z};}
    V operator-(V b) const{return {x-b.x,y-b.y,z-b.z};}
    V operator-() const{return {-x,-y,-z};}
    V operator*(double s) const{return {x*s,y*s,z*s};}
    V operator/(double s) const{return *this*(1/s);}
    V& operator+=(V b){return *this=*this+b;}
    V& operator-=(V b){return *this=*this-b;}
    V& operator*=(double s){return *this=*this*s;}
};
inline V operator*(double s,V a){return a*s;}
inline double dot(V a,V b){return a.x*b.x+a.y*b.y+a.z*b.z;}
inline V cross(V a,V b){return {a.y*b.z-a.z*b.y,a.z*b.x-a.x*b.z,a.x*b.y-a.y*b.x};}
inline double norm(V a){return std::sqrt(dot(a,a));}
inline V unit(V a){double l=norm(a);return l>0?a/l:V{};}
inline V rotate(V a,double yaw){double c=std::cos(yaw),s=std::sin(yaw);return {c*a.x-s*a.y,s*a.x+c*a.y,a.z};}
inline void to_json(J& j,const V& a){j=J::array({a.x,a.y,a.z});}
inline void from_json(const J& j,V& a){
    if(!j.is_array()||j.size()!=3) throw Error("INVALID_ARGUMENT","Expected 3D vector");
    a={j.at(0).get<double>(),j.at(1).get<double>(),j.at(2).get<double>()};
}
using Triangle=std::array<V,3>;
// Unit rotor from principal body axes to world coordinates, stored as xyzw.
struct Rotor {
    V xyz{};
    double w=1;
    double length()const{return std::sqrt(dot(xyz,xyz)+w*w);}
    Rotor normalized()const{double n=length();return {xyz/n,w/n};}
    Rotor operator*(Rotor q)const{
        return {w*q.xyz+q.w*xyz+cross(xyz,q.xyz),w*q.w-dot(xyz,q.xyz)};
    }
    V transform(V v)const{return v+2*cross(xyz,w*v+cross(xyz,v));}
    V local(V v)const{return v-2*cross(xyz,w*v-cross(xyz,v));}
};
struct Body {
    std::string entity_id,body_id,shape_id,material_id="default";
    std::string mode="static",controller,kind="box",response="collision";
    V p,v,w,inertia{1,1,1},half{.5,.5,.5},offset;
    double yaw=0,radius=.5,half_height=0,mass=1,friction=.8,restitution=0;
    bool support=true,sleeping=false;
    unsigned layer=1,mask=~0u;
    std::vector<Triangle> triangles;
    J control=J::object(),settings=J::object();
    bool spatial=false;
    double reverse_from=0; // transient time origin for a reversed sensor sweep
    Rotor orientation{};
    V world_vector(V x)const{return spatial?orientation.transform(x):rotate(x,yaw);}
    V local_vector(V x)const{return spatial?orientation.local(x):rotate(x,-yaw);}
    V center()const{return p+world_vector(offset);}
    V velocity(V point)const{return v+cross(w,point-p);}
    bool dynamic()const{return mode=="dynamic";}
};
// A yaw-only pose represents arbitrary spin only for a centered isotropic sphere.
inline void require_spin(const Body& b){
    if(b.dynamic()&&b.kind=="sphere"&&(b.w.x||b.w.y)&&
       (b.inertia.x!=b.inertia.y||b.inertia.y!=b.inertia.z||norm(b.offset)>0))
        throw Error("CAPABILITY_UNAVAILABLE","Three-axis spin requires a centered isotropic sphere",
                    {{"body_id",b.body_id}});
}
inline bool filtered(const Body& a,const Body& b){return !(a.layer&b.mask)||!(b.layer&a.mask);}
using Bodies=std::vector<Body>;
inline bool supported_backend(std::string_view name){
    return name=="sweep"||name=="reference"||name=="block";
}
Body parse_body(const J& j);
J configure(const J& p);
void step(J& world,const J& intents);
}
