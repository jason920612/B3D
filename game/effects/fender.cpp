#include "fender.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <limits>
#include <vector>

namespace b3d::effects::fender {
namespace {
using V = std::array<double,3>;
using M = std::array<V,3>; // Column-major
using Cell = std::array<int,4>;
using Nodes = std::vector<V>;
V operator+(V a, V b) { return {a[0]+b[0],a[1]+b[1],a[2]+b[2]}; }
V operator-(V a, V b) { return {a[0]-b[0],a[1]-b[1],a[2]-b[2]}; }
V operator*(V a, double k) { return {a[0]*k,a[1]*k,a[2]*k}; }
double dot(V a,V b) { return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]; }
V cross(V a,V b) {
    return {a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]};
}
V mul(const M& a,V b) { return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]; }
M cof(const M& a) { return {cross(a[1],a[2]),cross(a[2],a[0]),cross(a[0],a[1])}; }
double det(const M& a) { return dot(a[0],cross(a[1],a[2])); }
M edges(const Nodes& x,Cell t) {
    return {x[t[1]]-x[t[0]], x[t[2]]-x[t[0]], x[t[3]]-x[t[0]]};
}
double inner(const M& a,const M& b) { return dot(a[0],b[0])+dot(a[1],b[1])+dot(a[2],b[2]); }
M strain(const M& f) {
    M e;
    const double mean=inner(f,f)/3.;
    for (int i=0;i<3;++i) for (int j=0;j<3;++j)
        e[i][j]=.5*(dot(f[i],f[j])-(i==j?mean:0.));
    return e;
}
void require(bool valid, const char* field) {
    if (!valid) throw Error("INVALID_ARGUMENT","Invalid tetrahedral fender parameter",{{"field",field}});
}
double number(const J& p,const char* name,double def,double low,double high) {
    if (!p.contains(name)) return def;
    const auto& v=p.at(name);
    require(v.is_number() && v>=low && v<=high,name);
    return v.get<double>();
}
int integer(const J& p,const char* name,int def,int low,int high) {
    require(!p.contains(name)||p.at(name).is_number_integer(),name);
    return static_cast<int>(number(p,name,def,low,high));
}
struct Tet {
    Cell ids;
    M gradients;
    double v0;
    Tet(Cell t,const Nodes& rest):ids(t) {
        M basis=edges(rest,t);
        double d=det(basis);
        require(d>0.,"tetrahedra");
        v0=d/6.;
        gradients=cof(basis);
        for (auto& g:gradients) g=g*(1./d);
    }
    M deformation(const Nodes& p) const {
        M a=edges(p,ids),f;
        for (int i=0;i<3;++i)
            f[i]=mul(a,{gradients[0][i],gradients[1][i],gradients[2][i]});
        return f;
    }
};
struct Volume {
    double min_v=std::numeric_limits<double>::max(), peak_error=0.;
    void sample(double j,double rest_v) {
        min_v=std::min(min_v,j*rest_v);
        peak_error=std::max(peak_error,std::abs(j-1.));
    }
    // A linear path in positions has a cubic determinant. Inspect both endpoints
    // and all stationary values so even a transient inversion fails the substep.
    void path(const M& f,const M& g,double v0) {
        M delta;
        for (int i=0;i<3;++i) delta[i]=g[i]-f[i];
        double a=det(f),end=det(g),b=inner(cof(f),delta),d=det(delta),c=end-a-b-d;
        sample(a,v0);
        sample(end,v0);
        auto at=[&](double t) {
            if (t>0 && t<1) sample(a+t*(b+t*(c+t*d)),v0);
        };
        double disc=c*c-3*d*b;
        if (disc<0) return;
        double q=-c-std::copysign(std::sqrt(disc),c);
        if (d!=0.) at(q/(3*d));
        if (q!=0.) at(b/q);
    }
};

struct Body {
    int n,plane,top;
    double side,mu,bulk,drag;
    Nodes rest,x,v;
    std::vector<double> mass;
    std::vector<Tet> cells;
    Volume volume;
    int accepted=0, attempts=0;
    double work=0.,loss=0.,reaction_impulse=0.;
    V support{};

    explicit Body(const J& s):
        n(s.at("subdivisions")),plane((n+1)*(n+1)),top(plane*n),side(s.at("side")),
        mu(s.at("shear_pa")),bulk(s.at("bulk_pa")),
        drag(s.at("damping").get<double>()/(s.at("density").get<double>()*side*side*side)),
        rest(s.at("rest_vertices").get<Nodes>()),x(s.at("vertices").get<Nodes>()),
        v(s.at("velocities").get<Nodes>()),mass(s.at("masses").get<std::vector<double>>()) {
        for (auto& cell:s.at("tetrahedra")) cells.emplace_back(cell.get<Cell>(),rest);
    }

    double potential(double& total_v) const {
        double energy=0.;
        total_v=0.;
        for (auto& e:cells) {
            M f=e.deformation(x),dev=strain(f);
            double j=det(f);
            total_v+=j*e.v0;
            energy+=e.v0*(mu*inner(dev,dev)+.5*bulk*(j-1.)*(j-1.));
        }
        return energy;
    }
    double kinetic() const {
        double k=0.;
        for (int i=0;i<top+plane;++i) k+=.5*mass[i]*dot(v[i],v[i]);
        return k;
    }
    void publish(J& s,double initial,double dt) const {
        double total_v=0.,elastic=potential(total_v),k=kinetic();
        s["vertices"]=x;
        s["velocities"]=v;
        double z=0.,vz=0.,lo=x[0][0],hi=lo;
        for (int i=0;i<top+plane;++i) {
            if (i>=top) {
                z+=x[i][2]-rest[i][2];
                vz+=v[i][2];
            }
            lo=std::min(lo,x[i][0]);
            hi=std::max(hi,x[i][0]);
        }
        s["height"]=side+z/plane;
        s["velocity"]=vz/plane;
        s["width"]=hi-lo;
        s["volume"]=total_v;
        s["min_signed_volume"]=volume.min_v;
        s["max_relative_volume_error"]=volume.peak_error;
        s["kinetic_energy"]=k;
        s["elastic_energy"]=elastic;
        s["dissipation"]=loss;
        s["work"]=work;
        s["energy_residual"]=elastic+k-initial-work+loss;
        s["load_force"]=reaction_impulse/dt;
        s["support_impulse"]=support;
        s["accepted_substeps"]=accepted;
    }

    // Discrete gradient. P:(F1-F0) equals the change in energy per rest volume.
    // Cofactors are quadratic on the substep so Simpson's rule is exact.
    bool forces(const Nodes& next,Nodes& f,Volume& sampled) const {
        std::fill(f.begin(),f.end(),V{});
        for (auto& e:cells) {
            M a=e.deformation(x),b=e.deformation(next);
            double ja=det(a),jb=det(b);
            if (!(jb>0.) || !std::isfinite(jb)) return false;
            sampled.path(a,b,e.v0);
            if (!(sampled.min_v>0.)) return false;
            M mid,p,ea=strain(a),eb=strain(b);
            for (int i=0;i<3;++i) mid[i]=(a[i]+b[i])*.5;
            M ca=cof(a),cb=cof(b),cm=cof(mid);
            double pressure=bulk*(.5*(ja+jb)-1.);
            for (int i=0;i<3;++i)
                p[i]=mul(mid,ea[i]+eb[i])*mu+(ca[i]+cm[i]*4.+cb[i])*(pressure/6.);
            for (int i=0;i<3;++i) {
                V df=mul(p,e.gradients[i])*(-e.v0);
                f[e.ids[i+1]]=f[e.ids[i+1]]+df;
                f[e.ids[0]]=f[e.ids[0]]-df;
            }
        }
        return true;
    }

    // Fixed-point iteration on midpoint velocities. Never commit an unfinished
    // iterate. Retry with half the step when the bulk modulus makes it too stiff.
    bool advance(double h,const Nodes& loads,bool plate) {
        int count=top+plane;
        Nodes next(count),f(count),vel=v,mid(count);
        for (int it=0;it<30;++it) {
            for (int i=0;i<count;++i) {
                mid[i]=(v[i]+vel[i])*.5;
                if (plate && i>=top) mid[i][2]=vel[i][2]=loads[i][2];
                next[i]=x[i]+mid[i]*h;
            }
            Volume sampled;
            if (!forces(next,f,sampled)) return false;
            double error=0.;
            for (int i=0;i<count;++i) {
                V external=plate?V{}:loads[i];
                V nv=(v[i]*(1.-.5*h*drag)+(f[i]+external)*(h/mass[i]))*(1./(1.+.5*h*drag));
                if (i<plane || (plate && i>=top)) nv[2]=vel[i][2];
                auto diff=nv-vel[i];
                if (!std::isfinite(dot(diff,diff))) return false;
                error=std::max(error,dot(diff,diff));
                vel[i]=nv;
            }
            if (error>1e-20) continue;
            for (int i=0;i<count;++i) {
                V dx=next[i]-x[i];
                double c=drag*mass[i];
                loss+=c*h*dot(mid[i],mid[i]);
                if (i<plane) support[2]-=h*f[i][2];
                if (plate && i>=top) {
                    double r=c*mid[i][2]-f[i][2],u=mid[i][2],old=v[i][2];
                    reaction_impulse+=h*r+mass[i]*(u-old);
                    work+=r*dx[2]+.5*mass[i]*(u*u-old*old);
                } else if (!plate) {
                    work+=dot(loads[i],dx);
                    reaction_impulse+=h*loads[i][2];
                }
            }
            volume.min_v=std::min(volume.min_v,sampled.min_v);
            volume.peak_error=std::max(volume.peak_error,sampled.peak_error);
            x=std::move(next);
            v=std::move(vel);
            ++accepted;
            return true;
        }
        return false;
    }
    void integrate(double h,const Nodes& loads,bool plate,int depth=0) {
        if (++attempts>512)
            throw Error("RESOURCE_EXHAUSTED","Tetrahedral fender subdivision budget exhausted");
        if (advance(h,loads,plate)) return;
        if (depth==6) throw Error("EXECUTION_FAILED","Tetrahedral fender inversion or non-convergence",
                                  {{"substep_s",h},{"accepted_substeps",accepted}});
        integrate(h*.5,loads,plate,depth+1);
        integrate(h*.5,loads,plate,depth+1);
    }
};
} // namespace

void init(J& s) {
    require(!s.contains("stiffness") && !s.contains("anchors"),"tetra material / supports");
    if (s.contains("solver") && s.at("solver")!="discrete_gradient")
        throw Error("CAPABILITY_UNAVAILABLE","Tetrahedral fender requires discrete_gradient");
    s["solver"]="discrete_gradient";
    s["substeps"]=integer(s,"substeps",8,1,64);
    s["subdivisions"]=integer(s,"subdivisions",1,1,2);
    s["damping"]=number(s,"damping",100.,0.,1e4);
    s["density"]=number(s,"density",30.,1.,1e4);
    s["side"]=number(s,"side",1.,.1,5.);
    s["shear_pa"]=number(s,"shear_pa",400.,10.,1e5);
    s["bulk_pa"]=number(s,"bulk_pa",50000.,1e3,1e6);
    s["drive"]=nullptr;
    int n=s.at("subdivisions"),stride=n+1;
    V origin=s.at("origin").get<V>();
    double side=s.at("side"),dx=side/n;
    Nodes rest;
    for (int z=0;z<=n;++z) for (int y=0;y<=n;++y) for (int x=0;x<=n;++x)
        rest.push_back(origin+V{x*dx-side*.5,y*dx-side*.5,z*dx});
    std::vector<Cell> mesh;
    std::vector<double> mass(rest.size());
    for (int z=0;z<n;++z) for (int y=0;y<n;++y) for (int x=0;x<n;++x) {
        int a=x+stride*(y+stride*z);
        int map[]={a,a+1,a+stride,a+stride+1,a+stride*stride,a+stride*stride+1,
                   a+stride*stride+stride,a+stride*stride+stride+1};
        for (Cell t:std::array<Cell,6>{{{0,1,3,7},{0,3,2,7},{0,2,6,7},{0,6,4,7},{0,4,5,7},{0,5,1,7}}}) {
            for (int& id:t) id=map[id];
            mesh.push_back(t);
            double m=Tet(t,rest).v0*s.at("density").get<double>()/4.;
            for (int i:t) mass[i]+=m;
        }
    }
    if (s.contains("tetrahedra")) {
        const auto& requested=s.at("tetrahedra");
        require(requested.is_array() && requested.size()==mesh.size(),"tetrahedra");
        for (auto& t:requested) {
            require(t.is_array() && t.size()==4,"tetrahedra");
            for (auto& id:t) require(id.is_number_integer() && id>=0 && id<rest.size(),"tetrahedra");
            require(det(edges(rest,t.get<Cell>()))>0.,"tetrahedra");
        }
        if (requested!=J(mesh)) throw Error("CAPABILITY_UNAVAILABLE","Only the generated fender topology is supported");
    }
    s["tetrahedra"]=mesh;
    s["rest_vertices"]=rest;
    s["vertices"]=rest;
    s["velocities"]=Nodes(rest.size());
    s["masses"]=mass;
    Body body(s);
    for (auto& e:body.cells) body.volume.sample(1.,e.v0);
    body.publish(s,0.,1.);
}

void step(J& s,const J& inputs,double dt) {
    Body body(s);
    auto& drive=s.at("drive");
    for (const auto& input:inputs) {
        const auto& p=input.at("payload");
        if (input.at("kind")=="release") {
            require(p.empty()||p==J{{"anchors",{"plate"}}},"release");
            drive=nullptr;
            continue;
        }
        require(input.at("kind")=="load" && p.contains("height")!=p.contains("force"),"load");
        int ticks=integer(p,"duration",1,1,1000000);
        if (p.contains("height")) {
            require(!p.contains("point") && !p.contains("node"),"height");
            drive={{"target",number(p,"height",body.side,.11*body.side,2.*body.side)},{"remaining",ticks}};
        } else {
            require(p.contains("node") && !p.contains("point"),"node");
            int id=integer(p,"node",-1,body.top,body.top+body.plane-1);
            auto& force=p.at("force");
            require(force.is_array() && force.size()==3,"force");
            for (auto& c:force) require(c.is_number() && std::abs(c.get<double>())<=1e6,"force");
            drive={{"node",id},{"force",force},{"remaining",ticks}};
        }
    }
    bool plate=drive.contains("target");
    Nodes loads(body.x.size());
    if (plate) {
        double interval=dt*std::max(1,drive.at("remaining").get<int>());
        for (int i=body.top;i<body.top+body.plane;++i)
            loads[i][2]=(body.rest[i][2]-body.side+drive.at("target").get<double>()-body.x[i][2])/interval;
    } else if (drive.contains("force")) loads[drive.at("node").get<int>()]=drive.at("force").get<V>();
    int substeps=s.at("substeps");
    double total=0.,start=body.potential(total)+body.kinetic();
    for (int i=0;i<substeps;++i) body.integrate(dt/substeps,loads,plate);
    if (!drive.is_null() && drive.at("remaining")>0) {
        drive["remaining"]=drive.at("remaining").get<int>()-1;
        if (!plate && drive.at("remaining")==0) drive=nullptr;
    }
    body.publish(s,start,dt);
}
} // namespace b3d::effects::fender
