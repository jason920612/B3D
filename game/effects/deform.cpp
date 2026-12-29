#include "common.hpp"
#include "fender.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <set>
#include <vector>

namespace b3d::effects {
namespace {
using Vec = std::array<double,3>;
using Nodes = std::vector<Vec>;
Vec operator+(Vec a, Vec b) { return {a[0]+b[0],a[1]+b[1],a[2]+b[2]}; }
Vec operator-(Vec a, Vec b) { return {a[0]-b[0],a[1]-b[1],a[2]-b[2]}; }
Vec operator*(Vec a, double b) { return {a[0]*b,a[1]*b,a[2]*b}; }
double dot(Vec a, Vec b) { return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]; }
double length(Vec a) { return std::sqrt(dot(a,a)); }
Vec cross(Vec a, Vec b) {
    return {a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]};
}
void require_input(bool ok, std::string field) {
    if (!ok) throw Error("INVALID_ARGUMENT","Invalid deformation parameter",{{"field",field}});
}
double bounded(const J& j, const char* key, double default_value, double lo, double hi) {
    if (!j.contains(key)) return default_value;
    const auto& x=j.at(key);
    require_input(x.is_number() && x>=lo && x<=hi,key);
    return x.get<double>();
}
int integer(const J& j, const char* key, int def, int lo, int hi) {
    require_input(!j.contains(key)||j.at(key).is_number_integer(), key);
    return static_cast<int>(bounded(j,key,def,lo,hi));
}
Vec vector3(const J& j) {
    require_input(j.is_array() && j.size()==3,"xyz");
    for (const auto& x:j) require_input(x.is_number() && std::abs(x.get<double>())<=1e6,"xyz");
    return j.get<Vec>();
}
[[noreturn]] void fail(const J& s, const char* why, double residual) {
    throw Error("EXECUTION_FAILED",why,{{"system_id",s.at("system_id")},{"residual",residual},
        {"anchors",s.value("anchors",J::array())},{"region",s.at("type")}});
}

// Closest pair is on an endpoint projection or at the interior stationary pair.
double separation(Vec a, Vec b, Vec c, Vec d) {
    Vec u=b-a,v=d-c,n=cross(u,v);
    auto distance=[](Vec r, Vec e) {
        return length(r-e*std::clamp(dot(r,e)/dot(e,e),0.,1.));
    };
    double best=std::min({distance(a-c,v),distance(b-c,v),distance(c-a,u),distance(d-a,u)});
    if (dot(n,n)>0) {
        double x=dot(cross(c-a,v),n)/dot(n,n), y=dot(cross(c-a,u),n)/dot(n,n);
        if (x>=0 && x<=1 && y>=0 && y<=1) best=std::min(best,length((a+u*x)-(c+v*y)));
    }
    return best;
}
void sweep(J& s) {
    require_input(s.contains("motion"),"motion");
    for (const auto* key:{"edge_a","edge_b"}) {
        require_input(s.contains(key)&&s.at(key).is_array()&&s.at(key).size()==2,key);
        require_input(length(vector3(s.at(key)[0])-vector3(s.at(key)[1]))>1e-8,key);
    }
    const auto& a=s.at("edge_a"); const auto& b=s.at("edge_b");
    Vec x=vector3(a[0]), y=vector3(a[1]), p=vector3(b[0]), q=vector3(b[1]);
    Vec motion=vector3(s.at("motion"));
    double radius=bounded(s,"thickness",.02,0.,1e3);
    auto gap=[&](double t){return separation(x,y,p+motion*t,q+motion*t);};
    // Distance to a fixed convex Minkowski difference is convex along a line.
    double lo=0.,hi=1.;
    for(int i=0;i<96;++i) {
        double u=(2*lo+hi)/3, v=(lo+2*hi)/3;
        if(gap(u)<=gap(v)) hi=v; else lo=u;
    }
    double t=(lo+hi)/2;
    if (gap(0)<=gap(t)) t=0;
    if (gap(1)<gap(t)) t=1;
    s["minimum_distance"]=gap(t);
    s["contact_interval"]=nullptr;
    if (gap(t)>radius) {
        if (gap(t)-radius<=1e-10) fail(s,"Unresolved grazing edge contact",gap(t)-radius);
        return;
    }
    auto boundary=[&](double outside) {
        if (gap(outside)<=radius) return outside;
        double inside=t;
        for(int i=0;i<60;++i) {
            double mid=(inside+outside)/2;
            if(gap(mid)<=radius) inside=mid; else outside=mid;
        }
        return inside;
    };
    s["contact_interval"]={boundary(0),boundary(1)};
}

// Affine incompressible compression mode. The base centre is attached, sides slide.
const J cube_tets={{0,1,3,7},{0,3,2,7},{0,2,6,7},{0,6,4,7},{0,4,5,7},{0,5,1,7}};
void deform_surface(J& s, double h) {
    double side=s.at("side");
    if (!(h>side*.1 && h<side*3.)) fail(s,"Fender outside compression range",h-side);
    Vec origin=s.at("origin").get<Vec>();
    double width=side*std::sqrt(side/h);
    Nodes points;
    for (int i=0;i<8;++i)
        points.push_back(origin+Vec{(i&1)?.5*width:-.5*width,(i&2)?.5*width:-.5*width,(i&4)?h:0.});
    double volume=0,minimum=side*side*side;
    for(const auto& tet:s.at("tetrahedra")) {
        auto id=tet.get<std::array<int,4>>();
        Vec a=points.at(id[0]);
        double v=dot(points.at(id[1])-a,cross(points.at(id[2])-a,points.at(id[3])-a))/6.;
        if (!(v>0.)) fail(s,"Inverted or degenerate fender cell",v);
        minimum=std::min(v,minimum);
        volume+=v;
    }
    s["vertices"]=points;
    s["height"]=h;
    s["width"]=width;
    s["volume"]=volume;
    s["min_signed_volume"]=minimum;
}
void soft_step(J& s,const J& inputs,double dt) {
    double h=s.at("height"), v=s.at("velocity"), side=s.at("side");
    double k=s.at("stiffness"), c=s.at("damping"), m=s.at("modal_mass");
    for (const auto& input:inputs) {
        const auto& p=input.at("payload");
        if(input.at("kind")=="release") {
            require_input(p.empty()||p==J{{"anchors",{"plate"}}},"release");
            s["drive"]=nullptr;
            continue;
        }
        require_input(input.at("kind")=="load" && p.contains("height")!=p.contains("force"),"load");
        int duration=integer(p,"duration",1,1,1000000);
        if(p.contains("height")) {
            double target=bounded(p,"height",side,side*.11,side*2.);
            s["drive"]={{"target",target},{"remaining",duration}};
        } else {
            require_input(p.contains("point"),"point");
            Vec point=vector3(p.at("point"))-s.at("origin").get<Vec>(), force=vector3(p.at("force"));
            require_input(std::abs(point[0])<=1e-7 && std::abs(point[1])<=1e-7 &&
                          std::abs(point[2]-h)<=1e-6 && force[0]==0 && force[1]==0,"axial load");
            s["drive"]={{"force",force[2]},{"remaining",duration}};
        }
    }
    int n=s.at("substeps");
    double step=dt/n, work=0.,dissipation=0.,reaction=0.;
    J& drive=s.at("drive");
    bool plate=drive.contains("target");
    double f=drive.contains("force")?drive.at("force").get<double>():0.;
    double u=plate?(drive.at("target").get<double>()-h)/(dt*std::max(1,drive.at("remaining").get<int>())):0.;
    auto energy=[&](){return .5*k*(side-h)*(side-h)+.5*m*v*v;};
    const double before=energy();
    double smallest=s.at("min_signed_volume");
    for (int j=0;j<n;++j) {
        double old=v;
        if (plate) v=u;
        else if (s.at("solver")=="force") v+=step*(f-c*v+k*(side-h))/m;
        else v=(m*v+step*(f+k*(side-h)))/(m+step*(c+step*k));
        double dx=v*step;
        double drag=plate||s.at("solver")=="xpbd"?c*v:c*old;
        // Prescribed plate work integrates spring, viscous drag and change in K.
        double resistance=k*(h+dx*.5-side)+drag;
        reaction+=plate?resistance+m*(v-old)/step:f;
        work+=plate?resistance*dx+.5*m*(v*v-old*old):f*dx;
        dissipation+=c*step*(plate||s.at("solver")=="xpbd"?v*v:old*old);
        h+=dx;
        deform_surface(s,h);
        smallest=std::min(smallest,s.at("min_signed_volume").get<double>());
    }
    if (!drive.is_null() && drive.at("remaining")>0) {
        drive["remaining"]=drive.at("remaining").get<int>()-1;
        if (!plate && drive.at("remaining")==0) drive=nullptr;
    }
    s["min_signed_volume"]=smallest;
    s["velocity"]=v;
    s["load_force"]=reaction/n;
    s["work"]=work;
    s["dissipation"]=dissipation;
    s["elastic_energy"]=.5*k*(side-h)*(side-h);
    s["kinetic_energy"]=.5*m*v*v;
    s["energy_residual"]=energy()-before-work+dissipation;
}

struct Link {
    int a,b;
    double rest,k,lambda=0;
};
std::vector<Link> links(const J& s) {
    int cols=s.at("cols"),rows=s.at("rows");
    double dx=s.at("width").get<double>()/(cols-1),dz=s.at("height").get<double>()/(rows-1);
    double stretch=s.at("stretch"),shear=s.at("shear"),bend=s.at("bend");
    std::vector<Link> out;
    for(int r=0;r<rows;++r) for(int c=0;c<cols;++c) {
        int i=r*cols+c;
        if(c+1<cols) out.push_back({i,i+1,dx,stretch});
        if(r+1<rows) out.push_back({i,i+cols,dz,stretch});
        if(c+1<cols && r+1<rows && shear>0) {
            out.push_back({i,i+cols+1,std::hypot(dx,dz),shear});
            out.push_back({i+1,i+cols,std::hypot(dx,dz),shear});
        }
        if(c+2<cols && bend>0) out.push_back({i,i+2,2*dx,bend});
        if(r+2<rows && bend>0) out.push_back({i,i+2*cols,2*dz,bend});
    }
    for(const auto& seam:s.at("seams")) {
        int a=integer(seam,"a",-1,0,rows*cols-1),b=integer(seam,"b",-1,0,rows*cols-1);
        require_input(a>=0 && b>=0 && a!=b,"seams");
        double dist=std::hypot(dx*(a%cols-b%cols),dz*(a/cols-b/cols));
        out.push_back({a,b,dist,bounded(seam,"stiffness",stretch,.001,1e5)});
    }
    return out;
}
void cloth_step(J& s, const J& inputs, const Frame& frame) {
    Nodes x=s.at("vertices").get<Nodes>(), v=s.at("velocities").get<Nodes>();
    const int count=static_cast<int>(x.size()), n=s.at("substeps"), iterations=s.at("iterations");
    Vec center=s.at("origin").get<Vec>(),wind=vector3(frame.wind);
    double h=frame.dt/n,m=s.at("node_mass"),drag=s.at("damping"),gain=s.at("wind_gain");
    double gap=s.at("gap"),thick=s.at("thickness");
    auto anchors=s.at("anchors").get<std::set<int>>();
    J& drive=s.at("drive");
    J& loads=s.at("loads");
    for (const auto& input:inputs) {
        const auto& p=input.at("payload");
        if(input.at("kind")=="release") {
            require_input(p.contains("anchors") && p.at("anchors").is_array()&&!p.at("anchors").empty(),"anchors");
            for(const auto& id:p.at("anchors")) {
                require_input(id.is_number_integer()&&id>=0&&id<count&&anchors.erase(id.get<int>())==1,"anchors");
                drive.erase(id.dump());
            }
        } else {
            require_input(input.at("kind")=="load" && p.contains("targets")!=p.contains("force"),"load");
            int duration=integer(p,"duration",1,1,1000000);
            if (p.contains("gap")) gap=bounded(p,"gap",gap,0.,1e6);
            if (p.contains("targets")) {
                require_input(p.at("targets").is_array()&&!p.at("targets").empty(),"targets");
                std::set<int> seen;
                for(const auto& target:p.at("targets")) {
                    int i=integer(target,"index",-1,0,count-1);
                    require_input(anchors.contains(i)&&seen.insert(i).second&&target.contains("position"),"target");
                    drive[std::to_string(i)]={{"position",vector3(target.at("position"))},{"remaining",duration}};
                }
            } else {
                require_input(p.contains("point"),"point");
                Vec point=vector3(p.at("point")),force=vector3(p.at("force"));
                int nearest=-1;
                for (int i=0;i<count;++i) if (!anchors.contains(i) &&
                        (nearest<0 || length(x[i]-point)<length(x[nearest]-point))) nearest=i;
                require_input(nearest>=0 && loads.size()<128,"free node load");
                loads.push_back({{"index",nearest},{"force",force},{"remaining",duration}});
            }
        }
    }
    s["anchors"]=anchors;
    s["gap"]=gap;
    if (gap<thick) fail(s,"Cloth cannot fit between Y plates",thick-gap);
    double half=(gap-thick)*.5;
    Nodes displacement(count),forces(count);
    for (int i:anchors) {
        double excess=std::abs(x[i][1]-center[1])-half;
        if (excess>1e-12) fail(s,"Pinned vertex inside clamp",excess);
    }
    for(auto& [key,d]:drive.items()) {
        int i=std::stoi(key);
        Vec target=d.at("position").get<Vec>();
        if (std::abs(target[1]-center[1])>half+1e-12) fail(s,"Anchor outside clamp",std::abs(target[1]-center[1])-half);
        displacement[i]=(target-x[i])*(1./(d.at("remaining").get<int>()*n));
    }
    for(auto& load:loads) {
        int i=load.at("index");
        forces[i]=forces[i]+load.at("force").get<Vec>();
    }
    auto constraints=links(s);
    auto elastic=[&]() {
        double value=0;
        for (auto& e:constraints) {
            double d=length(x[e.a]-x[e.b])-e.rest;
            value+=.5*e.k*d*d;
        }
        return value;
    };
    auto kinetic=[&]() {
        double value=0;
        for (auto vel:v) value+=.5*m*dot(vel,vel);
        return value;
    };
    double initial=elastic()+kinetic(),anchor_work=0,external_work=0,loss=0,correction=0;
    double peak=0,extension=0,contact_loss=0;
    const bool xpbd=s.at("solver")=="xpbd";
    const double decay=std::exp(-drag*h);
    for (int sub=0;sub<n;++sub) {
        // Massless kinematic attachments move first. Exact work of this split
        // equals the spring potential change at fixed free node positions.
        double start=elastic();
        for(int i:anchors) x[i]=x[i]+displacement[i];
        anchor_work+=elastic()-start;
        const Nodes old=x;
        for(auto& e:constraints) {
            e.lambda=0;
            if (xpbd) continue;
            Vec r=x[e.b]-x[e.a];
            double len=length(r);
            if (len<1e-12) fail(s,"Collapsed cloth edge",len);
            Vec dv=r*(h*e.k*(len-e.rest)/(len*m));
            if (!anchors.contains(e.a)) v[e.a]=v[e.a]+dv;
            if (!anchors.contains(e.b)) v[e.b]=v[e.b]-dv;
        }
        for(int i=0;i<count;++i) if(!anchors.contains(i)) {
            loss+=.5*m*dot(v[i],v[i])*(1-decay*decay);
            v[i]=v[i]*decay+(forces[i]*(1/m)+wind*gain)*h;
            x[i]=x[i]+v[i]*h;
        }
        for(int pass=0;pass<(xpbd?iterations:1);++pass) {
            if(xpbd) for(auto& e:constraints) {
                double wa=anchors.contains(e.a)?0:1/m,wb=anchors.contains(e.b)?0:1/m;
                Vec r=x[e.b]-x[e.a];
                double len=length(r),alpha=1./(e.k*h*h);
                if (len<1e-12) fail(s,"Collapsed cloth edge",len);
                double dl=-(len-e.rest+alpha*e.lambda)/(wa+wb+alpha);
                e.lambda+=dl;
                x[e.a]=x[e.a]-r*(wa*dl/len);
                x[e.b]=x[e.b]+r*(wb*dl/len);
            }
            for(int i=0;i<count;++i) if (!anchors.contains(i)) {
                double clamped=std::clamp(x[i][1],center[1]-half,center[1]+half);
                correction+=std::abs(clamped-x[i][1]);
                x[i][1]=clamped;
            }
        }
        for(int i=0;i<count;++i) if (!anchors.contains(i)) {
            Vec delta=x[i]-old[i];
            external_work+=dot(forces[i]+wind*(gain*m),delta);
            v[i]=delta*(1/h);
            // Remove inward velocity only. Penetration recovery is never a bounce.
            double y=x[i][1]-center[1];
            if ((y>=half-1e-12 && v[i][1]>0) || (y<=-half+1e-12 && v[i][1]<0) ||
                std::abs(old[i][1]-center[1])>half) {
                contact_loss+=.5*m*v[i][1]*v[i][1];
                v[i][1]=0;
            }
            double speed=length(v[i]);
            if (!(speed<1e5)) fail(s,"Cloth integration diverged",speed);
            peak=std::max(peak,speed);
        }
        for(const auto& e:constraints) extension=std::max(extension,length(x[e.a]-x[e.b])/e.rest-1.);
    }
    auto expired=[](J& d) {
        d["remaining"]=d.at("remaining").get<int>()-1;
        return d.at("remaining")==0;
    };
    for(auto it=drive.begin();it!=drive.end();) {
        if(expired(it.value())) it=drive.erase(it); else ++it;
    }
    for(auto it=loads.begin();it!=loads.end();) {
        if(expired(*it)) it=loads.erase(it); else ++it;
    }
    s["vertices"]=x;
    s["velocities"]=v;
    s["wind"]=wind;
    s["peak_speed"]=peak;
    s["max_stretch"]=extension;
    s["anchor_work"]=anchor_work;
    s["external_work"]=external_work;
    s["dissipation"]=loss;
    s["contact_loss"]=contact_loss;
    s["correction"]=correction;
    s["elastic_energy"]=elastic();
    s["kinetic_energy"]=kinetic();
    s["energy_residual"]=elastic()+kinetic()-initial-anchor_work-external_work+loss+contact_loss;
    std::vector<double> multipliers;
    for(const auto& e:constraints) multipliers.push_back(e.lambda);
    s["multipliers"]=multipliers;
}
} // namespace

void deform_init(J& s) {
    if (s.at("type")=="ccd") {
        sweep(s);
        return;
    }
    if (s.value("self_collision",false))
        throw Error("CAPABILITY_UNAVAILABLE","Cloth self-collision unavailable");
    Vec center=s.contains("origin")?vector3(s.at("origin")):Vec{};
    s["origin"]=center;
    if (s.at("type")=="soft" && s.contains("model") && s.at("model")!="axial") {
        if (s.at("model")!="tetra") throw Error("CAPABILITY_UNAVAILABLE","Unknown fender model");
        fender::init(s);
        return;
    }
    s["solver"]=s.value("solver","xpbd");
    if (s.at("solver")!="xpbd" && s.at("solver")!="force")
        throw Error("CAPABILITY_UNAVAILABLE","Unknown deformation solver");
    s["substeps"]=integer(s,"substeps",8,1,64);
    s["damping"]=bounded(s,"damping",s.at("type")=="soft"?100.:2.,0.,1e5);
    if (s.at("type")=="soft") {
        double side=bounded(s,"side",1.,.01,100.);
        s["side"]=side;
        s["density"]=bounded(s,"density",30.,.01,1e4);
        s["modal_mass"]=s.at("density").get<double>()*side*side*side/3.;
        s["stiffness"]=bounded(s,"stiffness",1000.,.01,1e6);
        s["velocity"]=0.;
        s["drive"]=nullptr;
        if(s.contains("tetrahedra")) {
            const auto& tets=s.at("tetrahedra");
            require_input(tets.is_array()&&tets.size()==6,"tetrahedra");
            for(const auto& tet:tets) {
                require_input(tet.is_array()&&tet.size()==4,"tetrahedron");
                for(const auto& i:tet) require_input(i.is_number_integer()&&i>=0&&i<=7,"tetrahedron");
            }
        } else s["tetrahedra"]=cube_tets;
        deform_surface(s,side);
        if(s.at("tetrahedra")!=cube_tets)
            throw Error("CAPABILITY_UNAVAILABLE","Fender requires the six-cell cube stencil");
        return;
    }
    int cols=integer(s,"cols",3,2,32),rows=integer(s,"rows",3,2,32);
    double w=bounded(s,"width",1.,.01,100.),h=bounded(s,"height",1.,.01,100.);
    s["cols"]=cols;
    s["rows"]=rows;
    s["width"]=w;
    s["height"]=h;
    s["iterations"]=integer(s,"iterations",4,1,32);
    s["areal_density"]=bounded(s,"areal_density",1.,.01,1e4);
    s["node_mass"]=s.at("areal_density").get<double>()*w*h/(rows*cols);
    s["stretch"]=bounded(s,"stretch",70.,.001,1e5);
    s["shear"]=bounded(s,"shear",20.,0.,1e5);
    s["bend"]=bounded(s,"bend",5.,0.,1e5);
    s["wind_gain"]=bounded(s,"wind_gain",1.,0.,100.);
    s["thickness"]=bounded(s,"thickness",.02,.00001,1.);
    s["gap"]=bounded(s,"gap",1e6,0.,1e6);
    s["seams"]=s.value("seams",J::array());
    require_input(s.at("seams").is_array() && s.at("seams").size()<=1024,"seams");
    s["anchors"]=s.value("anchors",J::array({0,cols-1}));
    require_input(s.at("anchors").is_array(),"anchors");
    std::set<int> seen;
    for (const auto& i:s.at("anchors"))
        require_input(i.is_number_integer()&&i>=0&&i<cols*rows&&seen.insert(i.get<int>()).second,"anchors");
    if (s.at("gap")<s.at("thickness"))
        fail(s,"Cloth cannot fit between Y plates",s.at("thickness").get<double>()-s.at("gap").get<double>());
    Nodes points;
    for(int r=0;r<rows;++r) for(int c=0;c<cols;++c)
        points.push_back(center+Vec{w*(double(c)/(cols-1)-.5),0.,h*(.5-double(r)/(rows-1))});
    s["vertices"]=points;
    s["velocities"]=Nodes(points.size());
    s["loads"]=J::array();
    s["drive"]=J::object();
    s["multipliers"]=std::vector<double>(links(s).size());
}

void deform_step(J& s,const J& inputs,Frame& frame) {
    if(s.at("type")=="cloth") cloth_step(s,inputs,frame);
    else if(s.at("type")=="soft") {
        if (s.contains("model") && s.at("model")=="tetra") fender::step(s,inputs,frame.dt);
        else soft_step(s,inputs,frame.dt);
    }
    else require_input(inputs.empty(),"ccd");
}
} // namespace b3d::effects
