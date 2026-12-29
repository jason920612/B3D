#include "common.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <vector>

// A low-speed 3-D pressure-head network in a translating tank. Mass is held as
// reference volume. Pressure transport, slip impulse and wall reactions have
// distinct ledgers; no second particle population represents the same mass.
namespace b3d::effects {
namespace {
constexpr int N=4, steps=96;
constexpr double dx=1./N, area=dx*dx, g=9.81, c=35., bulk=c*c/g, rho=1000., mobility=.105;
using V=std::array<double,3>;
V operator+(V a,V b){return {a[0]+b[0],a[1]+b[1],a[2]+b[2]};}
V operator-(V a,V b){return {a[0]-b[0],a[1]-b[1],a[2]-b[2]};}
V operator*(V a,double b){return {a[0]*b,a[1]*b,a[2]*b};}
double dot(V a,V b){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];}
double length(V a){return std::sqrt(dot(a,a));}
V cross(V a,V b){return {a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]};}
void valid(bool ok,const char* key) {
    if(!ok) throw Error("INVALID_ARGUMENT","Invalid volume3d parameter",{{"field",key}});
}
double number(const J& o,const char* k,double def,double lo,double hi) {
    if(!o.contains(k)) return def;
    valid(o.at(k).is_number(),k);
    double x=o.at(k);
    valid(x>=lo&&x<=hi,k);
    return x;
}
V vec(const J& o,const char* k,V def={},double limit=100.) {
    if(!o.contains(k)) return def;
    auto& a=o.at(k);
    valid(a.is_array()&&a.size()==3,k);
    for(auto& x:a) valid(x.is_number()&&std::abs(x.get<double>())<=limit,k);
    return a.get<V>();
}
struct Cell {
    int i,j,k,tank;
    V center,p{},spin{};
    double capacity, v{}, before{}, source{}, net{}, head{};
    V face_out{};
    double z() const{return k*dx;}
    double occupied() const{return std::min(v,capacity);}
    double potential() const{
        return z()+occupied()/area+bulk*std::max(0.,v/capacity-1);
    }
    double energy() const{
        double q=occupied(), excess=v-q;
        return rho*g*(v*z()+(q*.5+excess)*q/area+bulk*.5*excess*excess/capacity);
    }
    double density() const{return v>0 ? rho*v/occupied():0.;}
    V velocity() const{return v>1e-15 ? p*(1/(rho*v)) : V{};}
};
struct Face {int a,b,axis;};
struct Ledger {
    V linear{},angular{};
    void add(V at,V impulse) {
        linear=linear+impulse;
        angular=angular+cross(at,impulse);
    }
};
struct Balance {double before{},v{},capacity=1.,in{},out{},swept{},transfer{},wet{};};
struct Grid {
    J& s;
    const int n,nx;
    bool open;
    std::array<Balance,2> tanks{};
    std::vector<Cell> cells;
    std::vector<Face> faces;
    Ledger support;
    double diffusion{}, slip_work{}, wall_loss{}, max_pressure{}, support_loss{}, actuator_work{};
    int wall_tests{}, contacts{};
    int idx(int i,int j,int k) const{return i+nx*(j+N*k);}
    Grid(J& state,bool init):s(state),n(s.contains("second_level_m")?2:1),nx(n*N),open(s.at("connected")) {
        for(int t=0;t<n;t++) {
            tanks[t].capacity=init ? 1. : s.at("cells")[t].at("capacity_m3").get<double>();
            if(init) tanks[t].v=number(s,t==0?"level_m":"second_level_m",.5,0.,1.);
        }
        cells.reserve(nx*N*N);
        for(int k=0;k<N;k++) for(int j=0;j<N;j++) for(int i=0;i<nx;i++) {
            int t=i/N;
            Cell a{i,j,k,t,{(i+.5)*dx,(j+.5)*dx,(k+.5)*dx},{},{},area*dx};
            if(!init) {
                auto& m=s.at("grid")[cells.size()];
                a.v=m.at("volume_m3");
                a.p=m.at("momentum_kg_m_s").get<V>();
                a.spin=m.at("spin_kg_m2_s").get<V>();
                tanks[t].v+=a.v;
                if(k==N-1) a.capacity=area*(tanks[t].capacity-a.z());
            }
            cells.push_back(a);
        }
        if(init) for(int t=0;t<n;t++) {
            // Invert the monotone column volume law. A full layer compresses
            // with the same pressure slope used in the face solve.
            auto fill=[](double h,int k) {
                double d=std::max(0.,h-k*dx);
                return area*(std::min(dx,d)+dx*std::max(0.,d-dx)/bulk);
            };
            double low=0.,high=1.;
            for(int l=0;l<60;l++){
                double h=(low+high)*.5,vol=0.;
                for(int k=0;k<N;k++) vol+=fill(h,k)*N*N;
                if(vol<tanks[t].v) low=h; else high=h;
            }
            for(auto& a:cells) if(a.tank==t) a.v=fill(low,a.k);
        }
        for(auto& a:cells) a.before=a.v;
        for(auto& b:tanks) b.before=b.v;
    }
    void topology() {
        for(int k=0;k<N;k++) for(int j=0;j<N;j++) for(int i=0;i<nx;i++) {
            int a=idx(i,j,k);
            if(i+1<nx&&(open||i+1!=N)) faces.push_back({a,a+1,0});
            if(j+1<N) faces.push_back({a,a+nx,1});
            if(k+1<N) faces.push_back({a,a+nx*N,2});
        }
    }
    Ledger momentum() const {
        Ledger total;
        for(auto& a:cells) {
            total.add(a.center,a.p);
            total.angular=total.angular+a.spin;
        }
        return total;
    }
    double surface(int i,int j) const {
        double h=0.;
        for(int k=0;k<N;k++) h+=cells[idx(i,j,k)].occupied()/area;
        return h;
    }
    void source(int t,double signed_v) {
        auto& b=tanks[t];
        if(signed_v>0) b.in+=signed_v;
        else b.out-=signed_v;
        b.v+=signed_v;
        // Uniform surface distributor. Drains remove slip momentum with water.
        if(signed_v>0.) {
            for(int k=0;k<N && signed_v>0.;k++) {
                double free=0.;
                for(auto& a:cells) if(a.tank==t&&a.k==k) free+=a.capacity-a.occupied();
                if(free<=0.) continue;
                double amount=std::min(signed_v,free);
                for(auto& a:cells) if(a.tank==t&&a.k==k) {
                    double d=amount*((a.capacity-a.occupied())/free);
                    a.v+=d;
                    a.source+=d;
                }
                signed_v-=amount;
            }
            if(signed_v>0.) for(auto& a:cells) if(a.tank==t&&a.k==N-1) {
                a.v+=signed_v*area;
                a.source+=signed_v*area;
            }
            return;
        }
        for(int k=N-1;k>=0 && signed_v<0.;k--) {
            double sum=0.;
            for(auto& a:cells) if(a.tank==t&&a.k==k) sum+=a.v;
            if(signed_v<0&&sum<=0) continue;
            double amount=std::max(signed_v,-sum);
            for(auto& a:cells) if(a.tank==t&&a.k==k) {
                double d=amount*(a.v/sum);
                if(d<0.) {
                    V dp=a.p*(d/a.v),dl=a.spin*(d/a.v);
                    support.add(a.center,dp);
                    support.angular=support.angular+dl;
                    a.p=a.p+dp;
                    a.spin=a.spin+dl;
                }
                a.v=std::max(0.,a.v+d);
                a.source+=d;
            }
            signed_v-=amount;
        }
    }

    // Transfer both extensive quantities at a common world point. Moving the
    // momentum representation to the new centre requires an intrinsic couple.
    double transfer(Cell& from,Cell& to,double q) {
        if(from.v<=0.) return 0.;
        q=std::min(q,from.v);
        double weight=q/from.v;
        V dp=from.p*weight, spin=from.spin*weight;
        from.p=from.p-dp;
        from.spin=from.spin-spin;
        to.p=to.p+dp;
        to.spin=to.spin+spin+cross(from.center-to.center,dp);
        from.v-=q; to.v+=q;
        from.net-=q; to.net+=q;
        if(from.tank!=to.tank) {
            tanks[from.tank].transfer-=q;
            tanks[to.tank].transfer+=q;
        }
        return q;
    }
    void walls(double dt) {
        // Free-slip face projection in the tank frame. A translated tank
        // changes world coordinates, never relative normal flux.
        for(auto& a:cells) {
            for(int axis=0;axis<3;axis++) {
                int slot=axis==0?a.i:(axis==1?a.j:a.k);
                int width=axis==0&&open?nx:N;
                if(slot%width!=0&&slot%width!=width-1) continue;
                int sign=slot%width==0?-1:1;
                ++wall_tests;
                if(sign*a.p[axis]>0.) {
                    V reaction{};
                    reaction[axis]=-a.p[axis];
                    support.add(a.center,reaction);
                    wall_loss+=.5*a.velocity()[axis]*a.p[axis];
                    a.p=a.p+reaction;
                    ++contacts;
                }
                double travel=sign*a.velocity()[axis]*dt;
                if(travel>0.) throw Error("EXECUTION_FAILED","Outward wall flux",
                     {{"axis",axis},{"relative_travel_m",travel}});
            }
        }
    }
    void solve(double dt) {
        if(dt!=1./60) throw Error("CAPABILITY_UNAVAILABLE","volume3d uses a fixed 60 Hz clock");
        // Round exp(-7/60)-1 once. Platform libm implementations of expm1
        // disagree by one ulp, which otherwise changes the replay digest.
        constexpr double damping=-0x1.c30b5504cc4aep-4;
        topology();
        walls(dt);
        double start=0.;
        for(auto& a:cells) start+=a.energy();
        double h=dt/steps;
        // CFL uses the steepest possible pressure derivative at a cut cell.
        for(auto& a:cells) if(6*h*mobility*bulk/a.capacity>=1.)
            throw Error("EXECUTION_FAILED","Thin piston cell needs a finer step",
                {{"cell",a.tank},{"capacity_m3",a.capacity}});
        for(int pass=0;pass<steps;pass++) {
            for(auto& a:cells) a.head=a.potential();
            for(auto face:faces) {
                auto& a=cells[face.a];
                auto& b=cells[face.b];
                double diff=a.head-b.head;
                double advect=.5*area*std::clamp(a.velocity()[face.axis]+b.velocity()[face.axis],-4.,4.);
                double q=h*(mobility*diff+advect);
                if((q>0.&&a.v>0.)||(q<0.&&b.v>0.)) {
                    double sent=q>0. ? transfer(a,b,q) : -transfer(b,a,-q);
                    slip_work-=rho*g*diff*h*advect*(sent/q);
                    a.face_out[face.axis]+=sent;
                }
            }
        }
        for(auto& a:cells) {
            start-=a.energy();
            a.head=a.potential();
            // Relax slip against fixed porous support. Record the applied
            // reaction, including the intrinsic angular component.
            V dp=a.p*damping,ds=a.spin*damping;
            support.add(a.center,dp);
            support.angular=support.angular+ds;
            support_loss-=.5*dot(a.velocity(),dp)*(2+damping);
            a.p=a.p+dp;
            a.spin=a.spin+ds;
        }
        walls(dt);
        diffusion=start;
        for(auto e:faces) {
            auto& a=cells[e.a]; auto& b=cells[e.b];
            if((a.head>b.head ? a.v : b.v)>1e-14)
                max_pressure=std::max(max_pressure,rho*g*std::abs(a.head-b.head));
        }
    }
    void report() {
        double total=0.,worst=0.,relative=0.;
        J grid=J::array(),summary=J::array();
        for(auto& b:tanks) b.v=0.;
        for(auto& a:cells) {
            auto& b=tanks[a.tank];
            b.v+=a.v; b.wet+=a.occupied();
            total+=a.v;
            double residual=a.v-a.before-a.source-a.net;
            worst=std::max(worst,std::abs(residual));
            relative=std::max(relative,std::abs(residual)/std::max({a.before,a.v,1e-12}));
            grid.push_back({{"index",{a.i,a.j,a.k}},{"volume_m3",a.v},{"capacity_m3",a.capacity},
                {"wet_m3",a.occupied()},{"rho_kg_m3",a.density()},
                {"pressure_pa",c*c*std::max(0.,a.density()-rho)},
                {"momentum_kg_m_s",a.p},{"spin_kg_m2_s",a.spin},{"before_m3",a.before},
                {"source_m3",a.source},{"net_m3",a.net},{"residual_m3",residual},
                {"face_out_m3",a.face_out}});
        }
        if(worst>1e-10) throw Error("EXECUTION_FAILED","3D cell balance",{{"residual_m3",worst}});
        s["max_absolute_residual_m3"]=worst; s["max_relative_residual"]=relative;
        s["pressure_residual_pa"]=max_pressure;
        s["mass_kg"]=total*rho;
        s["momentum_kg_m_s"]=momentum().linear+s.at("velocity_m_s").get<V>()*(total*rho);
        s["grid"]=std::move(grid);
        s["level_m"]=tanks[0].wet;
        if(n==2) s["second_level_m"]=tanks[1].wet;
        s["pressure_energy_loss_j"]=diffusion;
        s["slip_potential_change_j"]=slip_work;
        s["wall_loss_j"]=wall_loss;
        s["wall_work_j"]=actuator_work;
        s["slip_support_loss_j"]=support_loss;
        s["wall_tests"]=wall_tests;
        s["wall_contacts"]=contacts;
        for(int t=0;t<n;t++) {
            auto& b=tanks[t];
            double residual=b.v-b.before-b.in+b.out-b.transfer;
            if(std::abs(residual)>1e-10)
                throw Error("EXECUTION_FAILED","3D tank balance",{{"cell",t},{"residual_m3",residual}});
            summary.push_back({{"capacity_m3",b.capacity},{"volume_m3",b.v},{"level_m",b.wet},
                    {"world_z_m",s.at("origin_m")[2].get<double>()+b.wet},{"before_m3",b.before},
                    {"inlet_m3",b.in},{"outlet_m3",b.out},{"swept_m3",b.swept},
                    {"transfer_m3",b.transfer},{"residual_m3",residual}});
        }
        s["cells"]=std::move(summary);
    }
};

// One sphere with a full linear velocity, angular velocity and orientation.
// Positions and angular momentum use the translating tank's fixed local axes.
struct Ball {
    V x,v,w,initial_p,initial_l;
    std::array<double,4> q;
    double r,m,inertia;
    Ledger external,walls;
    explicit Ball(const J& b,int n,bool resume=false) {
        r=number(b,"radius_m",.09,.03,.20);
        m=number(b,"mass_kg",1.5,.1,100.);
        inertia=.4*m*r*r;
        x=vec(b,"position_m",n==2 ? V{1.45,.5,.75}:V{.45,.5,.45});
        v=vec(b,"velocity_m_s",{},resume?1e8:100.);
        w=vec(b,"omega_rad_s",{},resume?1e10:100.);
        q={1,0,0,0};
        if(b.contains("orientation_wxyz")) {
            auto& a=b.at("orientation_wxyz");
            valid(a.is_array()&&a.size()==4,"orientation_wxyz");
            double sum=0.;
            for(int i=0;i<4;i++){
                valid(a[i].is_number(),"orientation_wxyz");
                q[i]=a[i];
                sum+=q[i]*q[i];
            }
            valid(std::abs(sum-1)<1e-8,"orientation_wxyz");
        }
        initial_p=v*m; initial_l=cross(x,initial_p)+w*inertia;
    }
    J save() const {
        return {{"position_m",x},{"velocity_m_s",v},{"omega_rad_s",w},
                {"orientation_wxyz",q},{"mass_kg",m},{"radius_m",r}};
    }
    void apply(V at,V impulse) {
        v=v+impulse*(1/m);
        w=w+cross(at-x,impulse)*(1/inertia);
    }
    void load(const J& p) {
        valid(p.contains("force_n"),"force_n");
        V point=vec(p,"point_m",x);
        valid(length(point-x)<=r+1e-10,"point_m");
        external.add(point,vec(p,"force_n",{},10000.)*(1./60));
    }
    void couple(Grid& grid,double dt) {
        external.add(x,{0.,0.,-m*g*dt});
        v=v+external.linear*(1/m);
        w=w+(external.angular-cross(x,external.linear))*(1/inertia);
        int i=std::clamp(int(x[0]/dx),0,grid.nx-1),j=std::clamp(int(x[1]/dx),0,N-1);
        double h=std::clamp(grid.surface(i,j)-x[2]+r,0.,2*r);
        double volume=std::acos(-1.)*h*h*(r-h/3.);
        grid.s["displaced_m3"]=volume;
        if(h<=0.) return;
        // Centroid of a spherical cap, measured from its bottom.
        V point=x+V{0.,0.,h*(2*r/3.-h*.25)/(r-h/3.)-r};
        int k=std::clamp(int(point[2]/dx),0,N-1);
        while(k>0&&grid.cells[grid.idx(i,j,k)].v<1e-8) --k;
        auto& a=grid.cells[grid.idx(i,j,k)];
        if(a.v<1e-8) return;
        V arm=point-x;
        V rel=v+cross(w,arm)-a.velocity();
        double drag=35.*h/(2*r)*dt;
        double inverse=1./m+1./(rho*a.v)+dot(arm,arm)/inertia;
        V impulse=V{0.,0.,a.density()*g*volume*dt}-rel*(drag/(1+drag*inverse));
        apply(point,impulse);
        a.p=a.p-impulse;
        a.spin=a.spin-cross(point-a.center,impulse);
        grid.s["interface_point_m"]=point;
        grid.s["interface_impulse_ns"]=impulse;
        grid.s["drag_loss_j"]=dot(rel,rel)*drag/(1+drag*inverse);
    }
    void advance(Grid& grid,double dt) {
        double remaining=dt;
        // Earliest time of impact for the full sphere in local coordinates.
        // A perfectly inelastic wall only removes its own normal speed.
        for(int pass=0;pass<4&&remaining>0.;pass++) {
            int t=x[0]>=1.?1:0;
            double roof_speed=-grid.tanks[t].swept/dt;
            double roof=grid.tanks[t].capacity-roof_speed*remaining;
            V lo{(grid.open ? 0. : double(t))+r,r,r};
            V hi{(grid.open ? double(grid.n):double(t+1))-r,1-r,roof-r};
            double hit=remaining;
            int axis=-1;
            double boundary_speed=0.;
            for(int k=0;k<3;k++) {
                grid.wall_tests+=2;
                if(x[k]<lo[k]-1e-10||x[k]>hi[k]+1e-10)
                    throw Error("EXECUTION_FAILED","Sphere overlaps a tank wall",{{"axis",k}});
                for(int side=0;side<2;side++) {
                    double speed=k==2&&side==1 ? roof_speed : 0.;
                    double relative=v[k]-speed;
                    if(side==1 ? relative<=0 : relative>=0) continue;
                    double time=((side==1?hi[k]:lo[k])-x[k])/relative;
                    if(time<=hit) {hit=std::max(0.,time);axis=k;boundary_speed=speed;}
                }
            }
            x=x+v*hit;
            remaining-=hit;
            if(axis<0) break;
            V impulse{};
            impulse[axis]=m*(boundary_speed-v[axis]);
            walls.add(x,impulse);
            grid.wall_loss+=.5*impulse[axis]*impulse[axis]/m;
            grid.actuator_work+=impulse[axis]*boundary_speed;
            v[axis]=boundary_speed;
            grid.s["wall_hits"].push_back({{"axis",axis},{"fraction",1-remaining/dt},
                {"position_m",x},{"velocity_m_s",boundary_speed},{"impulse_ns",impulse}});
            grid.contacts++;
        }
        if(remaining>1e-12) throw Error("EXECUTION_FAILED","Sphere sweep budget");
        double speed=length(w);
        if(speed>0) {
            // Bound each half angle to 1/16 rad. The first omitted cosine
            // term is below 3e-20; avoid platform-specific libm rounding.
            if(speed*dt>.125*4096) throw Error("RESOURCE_EXHAUSTED","Sphere rotation budget");
            int count=std::max(1,static_cast<int>(std::ceil(speed*dt/.125)));
            auto u=w*(dt*.5/count);
            double z=dot(u,u);
            double a=1-z*(1./2-z*(1./24-z*(1./720-z*(1./40320-z/3628800))));
            V b=u*(1-z*(1./6-z*(1./120-z*(1./5040-z*(1./362880-z/39916800)))));
            for(int i=0;i<count;i++) {
                V old{q[1],q[2],q[3]};
                V updated=b*q[0]+old*a+cross(b,old);
                q={a*q[0]-dot(b,old),updated[0],updated[1],updated[2]};
            }
            V updated{q[1],q[2],q[3]};
            double n=std::sqrt(q[0]*q[0]+dot(updated,updated));
            for(auto& item:q) item/=n;
        }
    }
    void report(Grid& grid,const Ledger& old) const {
        auto current=grid.momentum();
        V bp=v*m-initial_p-external.linear-walls.linear;
        V bl=cross(x,v*m)+w*inertia-initial_l-external.angular-walls.angular;
        V fp=current.linear-old.linear-grid.support.linear;
        V fl=current.angular-old.angular-grid.support.angular;
        if(length(bp+fp)>1e-6+1e-4*length(bp)||length(bl+fl)>1e-6+1e-4*length(bl))
            throw Error("EXECUTION_FAILED","Interface impulse balance");
        grid.s["body"]=save();
        grid.s["exchange"]={{"body_impulse_ns",bp},{"body_angular_nms",bl},
            {"fluid_impulse_ns",fp},{"fluid_angular_nms",fl},{"external_impulse_ns",external.linear},
            {"external_angular_nms",external.angular},{"wall_impulse_ns",walls.linear},
            {"wall_angular_nms",walls.angular},{"fluid_support_ns",grid.support.linear},
            {"fluid_support_angular_nms",grid.support.angular},{"linear_residual_ns",length(bp+fp)},
            {"angular_residual_nms",length(bl+fl)}};
    }
};

void configure_input(Grid& grid,Ball& ball,const J& inputs,Frame& f) {
    auto& s=grid.s;
    bool release=false;
    for(auto& event:f.events)
        if(s.contains("partition_system_id")&&event.at("kind")=="fracture.break"&&
            event.at("system_id")==s.at("partition_system_id")) release=true;
    for(auto& item:inputs) {
        auto& p=item.at("payload");
        valid(p.is_object(),"payload");
        auto& kind=item.at("kind");
        if(kind=="load") {
            valid(s.contains("body"),"body");
            ball.load(p);
        } else if(kind=="release") {
            valid(grid.n==2&&p.value("anchor","")=="partition","anchor");
            release=true;
        } else {
            valid(kind=="flow"&&(p.contains("pistons")||p.contains("rate_m3_s")),"kind");
            valid(!p.contains("cell")||p.at("cell").is_number_integer(),"cell");
            int t=static_cast<int>(number(p,"cell",0.,0.,grid.n-1));
            if(p.contains("pistons")) {
                auto& pistons=p.at("pistons");
                valid(pistons.is_array()&&!pistons.empty()&&pistons.size()<=16,"pistons");
                for(auto& a:pistons) {
                    valid(a.is_object()&&a.contains("stroke_m")&&number(a,"area_m2",1.,1.,1.)==1.,"piston");
                    grid.tanks[t].swept+=number(a,"stroke_m",0.,-.1,.1);
                }
            }
            if(p.contains("rate_m3_s")) {
                auto& flows=s.at("flows");
                if(flows.size()>=256) throw Error("RESOURCE_EXHAUSTED","Too many active flows");
                valid(!p.contains("duration_ticks")||p.at("duration_ticks").is_number_integer(),"duration_ticks");
                flows.push_back({{"cell",t},{"rate",number(p,"rate_m3_s",0.,-60.,60.)},
                    {"left",static_cast<int>(number(p,"duration_ticks",1.,1.,1000000.))}});
            }
        }
    }
    if(release&&!grid.open) {
        grid.open=true;
        s["connected"]=true;
        s["components"]=J::array({J::array({0,1})});
        s["opened_tick"]=f.tick;
        f.events.push_back({{"kind","water.connected"},{"system_id",s.at("system_id")},{"tick",f.tick},
            {"before_m3",{grid.tanks[0].v,grid.tanks[1].v}}});
    }
    J keep=J::array();
    double source=s.at("source_m3");
    for(auto& item:s.at("flows")) {
        int t=item.at("cell");
        double v=std::clamp(item.at("rate").get<double>()*f.dt,-grid.tanks[t].v,source);
        if(v>0.) {
            s["source_debit_m3"]=s.at("source_debit_m3").get<double>()+v;
            source-=v;
        } else s["drained_m3"]=s.at("drained_m3").get<double>()-v;
        grid.source(t,v);
        item["left"]=item.at("left").get<int>()-1;
        if(item.at("left")>0) keep.push_back(item);
    }
    s["source_m3"]=source;
    s["flows"]=std::move(keep);
    for(auto& b:grid.tanks) b.capacity-=b.swept;
    for(int t=0;t<(grid.open?1:grid.n);t++) {
        double deficit=grid.tanks[t].v-grid.tanks[t].capacity;
        if(grid.open) deficit+=grid.tanks[1].v-grid.tanks[1].capacity;
        if(deficit>1e-12) throw Error("EXECUTION_FAILED","Sealed component over capacity",
            {{"tick",f.tick},{"cell",t},{"component",t},{"deficit_m3",deficit}});
    }
    for(auto& a:grid.cells) if(a.k==N-1) {
        double height=grid.tanks[a.tank].capacity;
        if(height<.975||height>1.10) throw Error("EXECUTION_FAILED","Piston out of grid range",
            {{"tick",f.tick},{"cell",a.tank},{"height_m",height}});
        a.capacity=area*(height-a.z());
    }
}
} // namespace

void volume_init(J& s) {
    bool body=s.contains("body");
    if(body!=(s.value("coupling","one_way")=="two_way")||s.value("ocean",false)||s.value("buoy",false)
       ||!s.value("sealed",true)||s.value("height_m",1.)!=1.||s.value("area_m2",1.)!=1.
       ||s.value("density_kg_m3",rho)!=rho)
        throw Error("CAPABILITY_UNAVAILABLE","volume3d supports sealed unit tanks and optional two-way body");
    valid(!body||s.at("body").is_object(),"body");
    valid(!s.contains("partition_system_id")||s.contains("second_level_m"),"partition_system_id");
    s["connected"]=false;
    s["components"]=J::array({J::array({0})});
    if(s.contains("second_level_m")) s["components"].push_back(J::array({1}));
    s["origin_m"]=vec(s,"origin_m",{},1e6);
    s["velocity_m_s"]=vec(s,"velocity_m_s",{},1e4);
    s["source_m3"]=number(s,"source_m3",1.,0.,1e6);
    s["source_debit_m3"]=0.;
    s["drained_m3"]=0.;
    s["flows"]=J::array();
    s["sealed"]=true;
    s["density_kg_m3"]=rho;
    s["sound_speed_m_s"]=c;
    s["mobility_m2_s"]=mobility;
    s["substeps"]=steps;
    s["wall_crossings"]=0;
    for(auto key:{"opened_tick","settled_tick","exchange","interface_point_m","interface_impulse_ns"})
        s.erase(key);
    Grid grid(s,true);
    if(body) {
        Ball ball(s.at("body"),grid.n);
        for(int i=0;i<3;i++) {
            double x=ball.x[i];
            valid(x>=ball.r&&x<=(i==0?grid.n:1)-ball.r&&(i!=0||std::abs(x-1.)>=ball.r),"position_m");
        }
        s["body"]=ball.save();
    }
    grid.report();
}
void volume_step(J& s,const J& inputs,Frame& f) {
    Grid grid(s,false);
    Ledger old=grid.momentum();
    Ball ball(s.value("body",J::object()),grid.n,true);
    configure_input(grid,ball,inputs,f);
    if(s.contains("body")) {
        if(grid.open&&(grid.tanks[0].capacity!=grid.tanks[1].capacity||
                       grid.tanks[0].swept!=grid.tanks[1].swept))
            throw Error("CAPABILITY_UNAVAILABLE","Connected sphere requires matching roof paths");
        s["wall_hits"]=J::array();
        s.erase("interface_point_m");
        s.erase("interface_impulse_ns");
        s["drag_loss_j"]=0.;
        ball.couple(grid,f.dt);
        ball.advance(grid,f.dt);
    }
    grid.solve(f.dt);
    if(s.contains("body")) ball.report(grid,old);
    s["origin_m"]=s.at("origin_m").get<V>()+s.at("velocity_m_s").get<V>()*f.dt;
    grid.report();
    if(grid.open&&std::abs(grid.tanks[0].wet-grid.tanks[1].wet)<.001&&!s.contains("settled_tick"))
        s["settled_tick"]=f.tick;
}
} // namespace b3d::effects
