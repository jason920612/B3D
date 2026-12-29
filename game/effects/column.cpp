#include "common.hpp"
#include <algorithm>
#include <array>
#include <cmath>

// A guided, watertight float in one limb of a fixed, equal-section U tube.
// Both columns participate in the same solve. The massless bend redirects the
// flow and has an optional linear pressure loss. See M17_COUPLING.md.
namespace b3d::effects {
namespace {
constexpr double g = 9.81;
using V = std::array<double, 3>;

void valid(bool ok, std::string_view field) {
    if (!ok) throw Error("INVALID_ARGUMENT", "Invalid two-way float input", {{"field",field}});
}

double number(const J& s, const char* key, double fallback, double minimum, double maximum) {
    valid(!s.contains(key) || s.at(key).is_number(), key);
    const double value = s.value(key, fallback);
    valid(minimum <= value && value <= maximum, key);
    return value;
}

void stable(bool ok, const char* reason, double residual) {
    if (!ok) throw Error("EXECUTION_FAILED", "Two-way float step outside model",
                         {{"constraint",reason},{"residual",residual}});
}

// Angular impulse about the world origin for a vertical impulse along (x,y).
V moment(double x, double y, double impulse) { return {y*impulse, -x*impulse, 0.}; }
V add(V a, V b) { return {a[0]+b[0], a[1]+b[1], a[2]+b[2]}; }
double norm(V a) { return std::hypot(a[0], a[1]); }

struct Columns {
    double a, rho, m, length, mass, span, x, y;
    explicit Columns(const J& s)
        : a(s.at("buoy_area_m2")), rho(s.at("density_kg_m3")), m(s.at("buoy_mass_kg")),
          length(s.at("wet_length_m")), mass(rho*a*length), span(s.at("column_spacing_m")),
          x(s.at("origin_m").at(0)), y(s.at("origin_m").at(1)) {}

    double body_energy(double z, double v, double height) const {
        return m*(.5*v*v + g*(z + .5*height));
    }
    double water_energy(double z, double h, double v) const {
        return .5*(mass*v*v + rho*a*g*(z*z + h*h));
    }
    void publish(J& s, double z, double h, double v, double z0, double h0) const {
        const double dz = z-z0;
        const double height = s.at("buoy_height_m");
        const double world_z = s.at("origin_m").at(2);
        const double tank_height = s.at("height_m");
        const double p0 = rho*a*z*v, p1 = -rho*a*h*v;
        const double volume = a*(z+h);
        const double residual = volume-a*length;
        stable(std::abs(residual) <= 1e-10*a*length, "volume_m3", residual);
        s["buoy_z_m"] = z;
        s["buoy_v_m_s"] = v;
        s["level_m"] = h;
        s["mass_kg"] = mass;
        s["displaced_m3"] = a*(h-z);
        s["momentum_kg_m_s"] = V{0,0,p0+p1};
        s["angular_momentum_kg_m2_s"] = add(moment(x-span/2,y,p0),moment(x+span/2,y,p1));
        s["buoy_energy_j"] = body_energy(z,v,height);
        s["liquid_energy_j"] = water_energy(z,h,v);
        s["cells"] = J::array();
        double worst = 0, relative = 0;
        for (int i=0; i<2; ++i) {
            const double level = i?h:z;
            const double before = a*(i?h0:z0);
            const double transfer = a*(i?-dz:dz);
            const double error = a*level-before-transfer;
            const double fraction = std::abs(error)/(a*level);
            stable(fraction <= 1e-8, "cell_volume_m3", error);
            worst = std::max(worst,std::abs(error));
            relative = std::max(relative,fraction);
            s["cells"].push_back({{"level_m",level},{"world_z_m",world_z+level},
                {"axis_x_m",x+(i?.5:-.5)*span},{"axis_y_m",y},
                {"surface_speed_m_s",i?-v:v},{"before_m3",before},{"volume_m3",a*level},
                {"mass_kg",rho*a*level},{"capacity_m3",a*tank_height},
                {"transfer_m3",transfer},{"residual_m3",error}});
        }
        s["max_absolute_residual_m3"] = worst;
        s["max_relative_residual"] = relative;
        s["min_wet_volume_m3"] = a*std::min(h,z);
    }
};
} // namespace

void column_init(J& s) {
    if (!s.value("buoy",false) || s.value("sealed",false) || s.value("ocean",false) ||
        s.contains("second_level_m") || s.contains("partition_system_id") ||
        s.contains("conductance_m2_s") || s.contains("viscosity_pa_s") || s.contains("source_m3") ||
        s.value("geometry","u_tube")!="u_tube")
        throw Error("CAPABILITY_UNAVAILABLE","Two-way coupling requires a guided float and a fixed U tube");
    if (!s.contains("origin_m")) s["origin_m"] = V{};
    valid(s.at("origin_m").is_array() && s.at("origin_m").size()==3,"origin_m");
    for (const auto& coord:s.at("origin_m"))
        valid(coord.is_number() && std::abs(coord.get<double>())<=1e7,"origin_m");
    if (s.contains("velocity_m_s") && s.at("velocity_m_s")!=J(V{}))
        throw Error("CAPABILITY_UNAVAILABLE","Moving U tubes are unsupported");
    const double a = number(s,"area_m2",1.,2e-6,1e4)/2;
    const double rho = number(s,"density_kg_m3",1000.,1.,2e4);
    const double wall = number(s,"height_m",1.,.001,1000.);
    const double h = number(s,"level_m",.6,1e-6,wall);
    const double height = number(s,"buoy_height_m",.4,.001,100.);
    const double m = number(s,"buoy_mass_kg",.5*rho*a*height,1e-6,rho*a*height);
    const double z = number(s,"buoy_z_m",h-m/(rho*a),1e-6,wall);
    const double v = number(s,"buoy_v_m_s",0.,-100.,100.);
    valid(h>z && h-z<height,"partial_immersion");
    valid(number(s,"buoy_area_m2",a,1e-6,1e4)==a,"buoy_area_m2");
    s["geometry"]="u_tube";
    s["backend_version"]=2;
    s["area_m2"]=2*a;
    s["density_kg_m3"]=rho;
    s["height_m"]=wall;
    s["buoy_area_m2"]=a;
    s["buoy_mass_kg"]=m;
    s["buoy_height_m"]=height;
    s["wet_length_m"]=z+h;
    s["column_spacing_m"]=number(s,"column_spacing_m",1.,1e-4,1000.);
    s["bend_damping_ns_m"]=number(s,"bend_damping_ns_m",0.,0.,1e8);
    s["signal_z_m"]=number(s,"signal_z_m",.35,0.,1e4);
    s["velocity_m_s"]=V{};
    s["connected"]=true;
    s["components"]=J::array({J::array({0,1})});
    s["wall_crossings"]=0;
    s["external_work_j"]=s["drag_loss_j"]=0.;
    s.erase("exchange");
    s.erase("buoy_force_n");
    Columns(s).publish(s,z,h,v,z,h);
}

void column_step(J& s, const J& inputs, Frame& f) {
    double applied = 0;
    for (const auto& input:inputs) {
        if (input.at("kind")!="load")
            throw Error("CAPABILITY_UNAVAILABLE","U tube supports only axial force loads");
        const auto& p=input.at("payload");
        valid(p.is_object() && p.size()==1 && p.contains("force_z_n"),"force_z_n");
        applied+=number(p,"force_z_n",0.,-1e9,1e9);
    }
    const Columns t(s);
    const double dt=f.dt, c=s.at("bend_damping_ns_m"), height=s.at("buoy_height_m");
    const double z0=s.at("buoy_z_m"), h0=s.at("level_m"), v0=s.at("buoy_v_m_s");
    const double mu=t.m+t.mass, k=t.rho*t.a*g;
    // Exact implicit midpoint solve for the linearly damped, constrained mode.
    const double drive=k*(h0-z0)-t.m*g+applied;
    const double vm=(mu*v0+.5*dt*drive)/(mu+.5*dt*(c+k*dt));
    const double v=2*vm-v0, dz=dt*vm, z=z0+dz, h=t.length-z;
    const double zm=.5*(z+z0), hm=.5*(h+h0), acc=(v-v0)/dt;
    const double wall=s.at("height_m");
    stable(z>=1e-6 && h<=wall && h>z && h-z<height, "immersion_m",
           std::min({z-1e-6,wall-h,h-z,height-(h-z)}));

    // Gauge pressures at the feet and the wetted face, sampled at the midpoint.
    const double right=t.rho*hm*(g-acc), left=right-c*vm/t.a;
    const double face=left-t.rho*zm*(g+acc), force=t.a*face;
    stable(right>=0 && left>=0 && face>=0,"gauge_pressure_pa",std::min({right,left,face}));
    const double turn=t.rho*t.a*vm*vm;
    const double rl=t.a*left+turn, rr=t.a*right+turn;
    // Reconstruct each side from momentum changes, not by negating the other.
    const double jb=t.m*(v-v0)+(t.m*g-applied)*dt;
    const double jl=t.rho*t.a*(z*v-z0*v0)+(k*zm-rl)*dt;
    const double jr=t.rho*t.a*(-h*v+h0*v0)+(k*hm-rr)*dt;
    const V lb=moment(t.x-t.span/2,t.y,jb);
    const V lw=add(moment(t.x-t.span/2,t.y,jl),moment(t.x+t.span/2,t.y,jr));
    const double p_error=std::abs(jb+jl+jr), l_error=norm(add(lb,lw));
    const double p_limit=1e-6+1e-4*std::abs(jb);
    stable(p_error<=p_limit && std::abs(force*dt-jb)<=p_limit,
           "impulse_ns",std::max(p_error,std::abs(force*dt-jb)));
    stable(l_error<=1e-6+1e-4*norm(lb),"angular_impulse_nms",l_error);

    const double loss=c*dt*vm*vm, work=applied*dz;
    const double eb=t.body_energy(z,v,height)-t.body_energy(z0,v0,height);
    const double ew=t.water_energy(z,h,v)-t.water_energy(z0,h0,v0);
    const double interface_work=force*dz;
    const double limit=1e-8+1e-11*(t.body_energy(z0,v0,height)+t.water_energy(z0,h0,v0));
    const double error=std::max(std::abs(eb-work-interface_work),std::abs(ew+loss+interface_work));
    stable(error<=limit,"energy_j",error);
    t.publish(s,z,h,v,z0,h0);
    s["buoy_force_n"]=force;
    s["external_work_j"]=s.at("external_work_j").get<double>()+work;
    s["drag_loss_j"]=s.at("drag_loss_j").get<double>()+loss;
    s["exchange"]={{"interface_force_n",force},{"applied_force_n",applied},
        {"foot_pressure_pa",{left,right}},{"wall_forces_n",{rl,rr}},
        {"body_impulse_ns",jb},{"liquid_impulse_ns",jl+jr},
        {"body_angular_impulse_nms",lb},{"liquid_angular_impulse_nms",lw},
        {"momentum_residual_ns",p_error},{"angular_residual_nms",l_error},
        {"interface_work_j",interface_work},{"dissipated_j",loss},{"external_work_j",work},
        {"energy_residual_j",eb+ew-work+loss}};
    const double threshold=s.at("signal_z_m");
    if (z0<threshold && z>=threshold)
        f.events.push_back({{"kind","buoy.rise"},{"system_id",s.at("system_id")},{"tick",f.tick},
                            {"buoy_z_m",z},{"level_m",h},{"source_debit_m3",0.}});
}
} // namespace b3d::effects
