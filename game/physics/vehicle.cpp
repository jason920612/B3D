#include "vehicle.hpp"
#include "ccd.hpp"

namespace b3d::physics {
namespace {
// 由懸吊上端往下掃球。查詢時支撐維持當下姿態，速度另在接觸點計算。
struct Patch {
    Body* road = nullptr;
    V normal, point, forward, left, relative, friction, impulse;
    double extension = 0;
    double spin = 0;
    double free_spin = 0;
};

Patch suspension(const Body& b, Bodies& all, V mount, double radius, double length) {
    Body wheel;
    wheel.kind = "sphere";
    wheel.radius = radius;
    wheel.p = mount + V{0,0,radius};
    wheel.v = {0,0,-(length+radius)/dt};
    Patch patch;
    for (auto& road : all) {
        if (&road == &b || (!b.body_id.empty() && road.body_id == b.body_id)
            || filtered(b,road) || !road.support || road.response != "collision") continue;
        std::optional<Hit> hit;
        if (road.mode=="static") hit = sweep(wheel, road, dt, 128, true);
        else {
            Body surface = road;
            surface.v = surface.w = {};
            hit = sweep(wheel, surface, dt, 128, true);
        }
        if (!hit || hit->normal.z > -.5) continue; // 側撞交由底盤處理
        const double extension = -wheel.v.z * hit->time - radius;
        if (patch.road && (patch.extension < extension ||
            (patch.extension == extension && patch.road->body_id <= road.body_id))) continue;
        patch.road = &road;
        patch.point = hit->point;
        patch.normal = -hit->normal;
        patch.extension = extension;
    }
    return patch;
}

double parameter(const J& j, const char* name, double fallback, double lo, double hi) {
    const double v = j.value(name, fallback);
    if (!(v >= lo && v <= hi))
        throw Error("INVALID_ARGUMENT", "Vehicle parameter outside supported range",
                    {{"field",name},{"min",lo},{"max",hi}});
    return v;
}

void reaction(Body& road, V point, V impulse) {
    road.v += impulse / road.mass;
    const V torque = cross(point-road.p, impulse);
    road.w.z += torque.z / road.inertia.z;
    if (road.kind == "sphere") {
        road.w.x += torque.x / road.inertia.x;
        road.w.y += torque.y / road.inertia.y;
    }
    road.sleeping = false;
}
}

static void wheels_step(Body& b, Bodies& all, const J& intent, V gravity, Tick tick, bool initial) {
    const J& config = b.settings;
    const double drive = parameter(intent, "drive", 0, -1, 1);
    const double steer = parameter(intent, "steer", 0, -1, 1);
    const double brake = parameter(intent, "brake", 0, 0, 1);
    if (!b.dynamic() || !(b.mass>0 && b.inertia.z>0))
        throw Error("INVALID_ARGUMENT","Vehicle requires dynamic chassis");
    const double radius = parameter(config,"wheel_radius_m",.32,.05,1);
    const double inertia = parameter(config,"wheel_inertia_kg_m2",1.2,.01,100);
    const double axle = parameter(config,"wheelbase_m",2.5,.2,10)/2;
    const double track = parameter(config,"track_m",1.5,.2,5)/2;
    const double rest = parameter(config,"suspension_length_m",.35,.05,2);
    const double speed_limit = parameter(config,"speed_limit_mps",30,.1,30);
    const double engine = parameter(config,"drive_torque_nm",500,0,10000);
    const double brakes = parameter(config,"brake_torque_nm",6000,0,20000);
    const double spring = parameter(config,"spring_n_per_m",b.mass*9.81/(4*.12),1,1e7);
    const double damper = parameter(config,"damper_ns_per_m",.7*std::sqrt(spring*b.mass),0,1e6);
    const auto& previous = b.control;
    J wheels = J::array();
    std::array<Patch,4> patches;
    V impulse{}, angular{}, external{}, external_angular{};
    double drive_work=0, brake_loss=0, platform_work=0, sliding_loss=0, damping_loss=0;
    double kinetic=0, elastic=0;
    unsigned grounded = 0;

    // 四輪共用底盤在該步起點的速度，避免依迭代順序破壞直行對稱性。
    for (std::size_t i=0;i<patches.size();++i) {
        const V mount = b.p + rotate({i<2 ? axle:-axle, i%2 ? -track:track,0},b.yaw);
        auto& patch = patches[i];
        patch = suspension(b,all,mount,radius,rest);
        const double angle = i<2 ? .5*steer : 0;
        const V heading = rotate({1,0,0},b.yaw+angle);
        double omega = dot(b.velocity(mount),heading)/radius;
        if (previous.contains("wheels") && previous.at("wheels").size()==4)
            omega = previous.at("wheels").at(i).at("omega_rad_s").get<double>();

        // 輪軸先承受驅動與制動，未用完的制動角衝量可抵抗輪胎回轉。
        const double torque = drive*engine*std::clamp((speed_limit
            -std::copysign(1.,drive)*omega*radius)/.5,0.,1.);
        const double driven = omega + torque*dt/inertia;
        const double spent = std::clamp(inertia*driven,-brake*brakes*dt,brake*brakes*dt);
        const double reserve = brake*brakes*dt-std::abs(spent);
        patch.free_spin = patch.spin = driven-spent/inertia;
        const double motor_j = torque*dt*(omega+driven)/2;
        double brake_j = spent*(driven+patch.spin)/2;
        drive_work += motor_j;

        double load=0, slip=0, compression=0, mu=0, fx=0, fy=0;
        if (patch.road) {
            auto& road = *patch.road;
            patch.relative = b.velocity(patch.point)-road.velocity(patch.point);
            const V n = patch.normal;
            patch.left = unit(cross(n,heading));
            patch.forward = cross(patch.left,n);
            compression = std::clamp(rest-patch.extension,0.,rest);
            const double normal_speed = dot(n,patch.relative);
            load = std::max(0.,spring*compression-damper*normal_speed);
            damping_loss += std::max(0.,(spring*compression-load)*normal_speed*dt);
            elastic += .5*spring*compression*compression;
            if (load>0) ++grounded;

            // 以四分之一底盤質量求消除滑移所需的衝量，鎖死輪不計自由轉動柔度。
            const double vx = dot(patch.relative,patch.forward), vy = dot(patch.relative,patch.left);
            const double slip_mps = patch.free_spin*radius-vx;
            slip = slip_mps/std::max(.5,std::abs(vx));
            const double inv = 4/b.mass + (road.dynamic() ? 4/road.mass : 0.);
            double jx = slip_mps/inv, jy = -vy/inv;
            if (std::abs(radius*jx)>reserve)
                jx = (slip_mps + std::copysign(reserve*radius/inertia,slip_mps))
                     / (inv+radius*radius/inertia);
            mu = road.friction;
            if (initial) jx=jy=0;
            const double magnitude = std::hypot(jx,jy);
            const double scale = magnitude>0 ? std::min(1.,mu*load*dt/magnitude) : 0.;
            jx *= scale;
            jy *= scale;
            fx = jx/dt;
            fy = jy/dt;
            patch.friction = patch.forward*jx + patch.left*jy;
            const double rolling = patch.free_spin-jx*radius/inertia;
            const double held = std::clamp(rolling*inertia,-reserve,reserve);
            patch.spin = rolling-held/inertia;
            brake_j += held*(patch.free_spin+patch.spin)/2;

            const V j = initial ? V{} : patch.friction + n*(load*dt);
            patch.impulse = j;
            impulse += j;
            angular += cross(patch.point-b.p,j);
            if (!road.dynamic()) {
                external += j;
                external_angular += cross(patch.point,j);
                platform_work += dot(road.velocity(patch.point),j);
            }
        }
        brake_loss += brake_j;
        kinetic += .5*inertia*patch.spin*patch.spin;
        wheels.push_back({
            {"wheel_id",i},{"steer_rad",angle},{"omega_rad_s",patch.spin},
            {"support_id",patch.road ? J(patch.road->entity_id) : J(nullptr)},
            {"material_id",patch.road ? J(patch.road->material_id) : J(nullptr)},
            {"point_m",patch.point},{"normal",patch.normal},{"grounded",load>0},
            {"compression_m",compression},{"travel_m",rest-compression},
            {"load_n",load},{"friction",mu},{"slip_ratio",slip},
            {"longitudinal_n",fx},{"lateral_n",fy},{"traction_n",patch.friction/dt},
            {"drive_power_w",motor_j/dt},{"brake_power_w",brake_j/dt}
        });
    }

    b.v += impulse/b.mass;
    b.w.z += angular.z/b.inertia.z;
    // 直立底盤鎖定俯仰和側傾。將約束反力矩與接觸外衝量分開追蹤。
    V restraint{-angular.x,-angular.y,0};
    if (!initial && (norm(impulse + gravity*(dt*b.mass))>1e-9 || drive!=0 || steer!=0)) b.sleeping=false;
    for (const auto& patch : patches) {
        if (!initial && patch.road && patch.road->dynamic()) {
            if (patch.road->kind!="sphere") {
                const V torque = cross(patch.point-patch.road->p,patch.impulse);
                restraint += V{torque.x,torque.y,0};
            }
            reaction(*patch.road,patch.point,-patch.impulse);
        }
    }
    for (const auto& patch : patches) {
        if (!patch.road) continue;
        const V after = b.velocity(patch.point)-patch.road->velocity(patch.point);
        const V average_sliding = (patch.relative + after - patch.forward*(radius*(patch.free_spin+patch.spin)))/2;
        sliding_loss += std::max(0.,-dot(average_sliding,patch.friction));
    }
    b.control = {
        {"tick",tick},{"wheels",std::move(wheels)},{"grounded",grounded>0},
        {"external_impulse_ns",external},{"external_angular_impulse_nms",external_angular+restraint},
        {"restraint_angular_impulse_nms",restraint},
        {"energy",{{"drive_work_j",drive_work},{"brake_loss_j",brake_loss},
                   {"sliding_loss_j",sliding_loss},{"damping_loss_j",initial?0.:damping_loss},
                   {"platform_work_j",platform_work},{"wheel_kinetic_j",kinetic},{"elastic_j",elastic}}}
    };
}

void initialize_vehicle(Body& b, Bodies& all) {
    wheels_step(b, all, J::object(), {}, 0, true);
}

void vehicle(Body& b, Bodies& all, const J& intent, V gravity, Tick tick) {
    wheels_step(b, all, intent, gravity, tick, false);
}
}
