#include "character.hpp"
#include "ccd.hpp"
#include <numbers>
#include <tuple>

namespace b3d::physics {
namespace {
constexpr double skin = 1e-6;
constexpr V up{0,0,1};

struct Block {
    Body* body = nullptr;
    Hit hit{};
    double fraction = 1;
    explicit operator bool() const { return body != nullptr; }
};

bool walkable(const Block& block, double min_z, double max_top, double time);

// 探頭與找落點在指定時刻進行。實際位移掃掠則保留兩方的相對運動。
Block cast(const Body& b, Bodies& all, V p, V delta, double start, double duration,
           double min_z = -1, double max_top = 0) {
    // 只讀掃掠探頭。每次重填所有會隨角色或區段改變的欄位，避免每次建 JSON 字典。
    thread_local Body probe;
    probe.kind = "capsule";
    probe.body_id = b.body_id;
    probe.radius = b.radius;
    probe.half_height = b.half_height;
    probe.p = p + rotate(b.offset,b.yaw);
    const double interval = duration > 0 ? duration : dt;
    probe.v = delta/interval;
    Block best;
    for (Body& target : all) {
        if (&b == &target || (!b.body_id.empty() && target.body_id == b.body_id)
            || filtered(b,target) || target.response != "collision") continue;
        // 直立、無側向偏移的膠囊，可以保守地排除在整段掃掠中水平區間不相交的鄰居。
        // 保留邊界容差及非標準旋轉輸入，由原本的 CCD 負責判定或報錯。
        if(target.kind=="capsule" && target.offset.x==0 && target.offset.y==0 &&
           target.w.x==0 && target.w.y==0 && target.triangles.empty()) {
            const double bound=probe.radius+target.radius+skin;
            const double horizon=start+duration;
            if(std::abs(target.p.y-probe.p.y)>bound+std::abs(delta.y)+std::abs(target.v.y)*horizon ||
               std::abs(target.p.x-probe.p.x)>bound+std::abs(delta.x)+std::abs(target.v.x)*horizon) continue;
        }
        const Body* obstacle = &target;
        std::optional<Body> sample;
        if ((start > 0 || duration == 0) && (dot(target.v,target.v) || dot(target.w,target.w))) {
            sample = target;
            sample->p += target.v*start;
            sample->yaw += target.w.z*start;
            if (duration == 0) sample->v = sample->w = {};
            obstacle = &*sample;
        }
        auto h = sweep(probe,*obstacle,interval);
        if (!h) continue;
        Block next{&target,*h,std::clamp(h->time/interval,0.,1.)};
        // 斜坡腳同時觸地，先保留可站立的面，再按穩定識別排序。
        if (best && min_z>=0 && next.hit.time==best.hit.time &&
            walkable(next,min_z,max_top,start)!=walkable(best,min_z,max_top,start)) {
            if (walkable(next,min_z,max_top,start)) best = next;
        } else if (!best || std::tie(h->time,target.entity_id,target.body_id,target.shape_id) <
                            std::tie(best.hit.time,best.body->entity_id,best.body->body_id,best.body->shape_id))
            best = next;
    }
    return best;
}

// 台階稜線的圓帽接觸法線會隨前進而變化。只允許踩上高度可及的箱頂，
// 斜坡則以實際三角面驗證坡限，避免沿陡坡邊界反覆踏高。
bool walkable(const Block& block, double min_z, double max_top, double time) {
    if (!block || !block.body->support || -block.hit.normal.z < skin) return false;
    const Body& t = *block.body;
    if (t.kind == "box") {
        double top = t.center().z + t.v.z*time + t.half.z;
        return top <= max_top + skin && std::abs(block.hit.point.z-top) <= skin;
    }
    auto index = static_cast<size_t>(block.hit.primitive_id);
    if (index < t.triangles.size()) {
        const auto& tri = t.triangles[index];
        V n = unit(cross(tri[1]-tri[0],tri[2]-tri[0]));
        if (std::abs(n.z)+skin < min_z) return false;
    }
    return -block.hit.normal.z + skin >= min_z;
}

V platform_velocity(const Block& ground, double time) {
    if (!ground) return {};
    return ground.body->velocity(ground.hit.point-ground.body->v*time);
}

V horizontal(V v) { return {v.x,v.y,0}; }

double setting(const Body& b, const char* key, double fallback) {
    double value = b.settings.value(key,fallback);
    if (!(value >= 0 && std::isfinite(value)))
        throw Error("INVALID_ARGUMENT","Invalid character setting",{{"field",key}});
    return value;
}

V input_pair(const J& intent, const char* key) {
    if (!intent.contains(key)) return {};
    const auto& v = intent.at(key);
    if (!v.is_array() || v.size()!=2 || !v[0].is_number() || !v[1].is_number())
        throw Error("INVALID_ARGUMENT","Expected a 2D vector",{{"field",key}});
    return {v[0].get<double>(),v[1].get<double>(),0};
}
}

static void advance_character(Body& b,Bodies& all,const J* intent,V move,V gravity,Tick tick,
                              CharacterMotion& motion) {
    const double speed = setting(b,"speed_mps",4);
    const double step = setting(b,"step_m",.25);
    const double angle = setting(b,"slope_deg",45);
    const double jump = setting(b,"jump_mps",5);
    const double push = setting(b,"push_force_n",160);
    if (angle >= 90 || b.kind!="capsule" || b.radius<=0 || b.half_height<0)
        throw Error("INVALID_ARGUMENT","Expected upright capsule and slope limit below 90 degrees");
    const double min_z = std::cos(angle*std::numbers::pi/180);
    const V start = b.p;
    const double foot = b.center().z-b.half_height-b.radius;
    const bool root = intent && intent->contains("root_delta");
    if (!(norm(move)<=1+1e-9) || move.z!=0 || (root && intent->contains("move")))
        throw Error("INVALID_ARGUMENT","Character movement exceeds one or conflicts with root_delta");
    J& c = b.control;
    if(intent) c["look"] = c.value("look",V{}) + input_pair(*intent,"look");
    Block floor = cast(b,all,start,-up*skin,0,0,min_z,foot+step);
    if (!walkable(floor,min_z,foot+step,0)) floor = {};
    V base = platform_velocity(floor,0);
    if (b.v.z > base.z+skin && !motion.grounded) floor = {};
    if (!floor) base = {};
    bool jumped = false;
    if (intent && intent->value("jump",false)) {
        const auto source = intent->value("source","local");
        const auto sequence = intent->value("sequence",tick);
        auto& seen = c["jump_sequences"];
        if (seen.is_null()) seen = J::object();
        if (!seen.contains(source) || sequence > seen.at(source).get<Tick>()) {
            seen[source] = sequence;
            jumped = bool(floor);
        }
    }
    V drive = root ? intent->at("root_delta").get<V>()/dt : move*speed;
    if (floor) b.v = base+drive;
    else if (root || norm(move)>0) b.v = horizontal(drive)+up*(b.v.z+drive.z);
    if (jumped) b.v.z += jump;
    const bool walking = floor && !jumped && std::abs(drive.z)<skin;
    if (!walking) b.v += gravity*dt;
    const V desired = b.v*dt;
    V delta = desired;
    double elapsed = 0;
    bool stepped = false;
    std::string pushed, blocked;
    V impulse{},angular{};
    double work = 0;
    motion.contacts.clear();
    auto record = [&](const Block& block, const char* phase, double time) {
        motion.contacts.push_back({phase,block.body->body_id,block.body->entity_id,
                                   block.hit.point,block.hit.normal,time});
    };
    if (jumped) record(floor,"jump",0);
    for (int iteration=0; iteration<6 && elapsed<dt; ++iteration) {
        double remain = dt-elapsed;
        Block wall = cast(b,all,b.p,delta,elapsed,remain);
        b.p += delta*wall.fraction;
        elapsed += remain*wall.fraction;
        if (!wall || wall.fraction>=1) break;
        delta *= 1-wall.fraction;
        V n = wall.hit.normal;
        Body& target = *wall.body;
        V surface = platform_velocity(wall,elapsed);
        V residual = delta-surface*(dt-elapsed);
        if (walking && step>0 && dot(horizontal(n),residual)>1e-12) {
            Block head = cast(b,all,b.p,up*step,elapsed,0);
            double lift = step*head.fraction;
            V raised = b.p+up*lift;
            if (lift>skin && !cast(b,all,raised,delta,elapsed,dt-elapsed)) {
                V down = -up*(lift+step+skin);
                Block landing = cast(b,all,raised+delta,down,dt,0,min_z,foot+step+base.z*dt);
                if (walkable(landing,min_z,foot+step+base.z*dt,dt)) {
                    record(wall,"step",elapsed);
                    b.p = raised+delta+down*landing.fraction;
                    stepped = true;
                    break;
                }
            }
        }
        record(wall,"block",elapsed);
        if (dot(horizontal(n),residual)>1e-12) blocked = target.entity_id;
        if (pushed.empty() && target.dynamic() && push>0 && dot(drive,horizontal(n))>0) {
            V direction = unit(horizontal(n));
            double closing = dot(b.v-target.v,direction);
            if (closing>0) {
                impulse = direction*std::min(push*(dt-elapsed),closing*target.mass);
                angular = cross(target.p,impulse);
                V before = target.v;
                target.v += impulse/target.mass;
                target.sleeping = false;
                work = dot(impulse,(before+target.v)*.5);
                pushed = target.body_id;
            }
        }
        // 不可踏上的邊與陡坡只允許沿牆滑移，不能由水平操作取得向上的速度。
        if (n.z < 0 && (walking || -n.z<min_z) && norm(horizontal(n))>skin && residual.z>=0)
            n = unit(horizontal(n));
        delta -= n*std::max(0.,dot(residual,n));
        b.v -= n*std::max(0.,dot(b.v-surface,n));
        if (norm(delta)<1e-12) break;
    }

    Block support;
    if (!jumped && (walking || b.v.z<=0)) {
        V probe = -up*(walking ? step+skin : skin);
        double top = b.center().z-b.radius-b.half_height+step;
        support = cast(b,all,b.p,probe,dt,0,min_z,top);
        if (!walkable(support,min_z,top,dt)) support = {};
        if (support) {
            record(support,"support",dt);
            b.p += probe*support.fraction;
            b.v.z = platform_velocity(support,dt).z;
        }
    }
    V local{};
    if (support) {
        const Body& s = *support.body;
        local = rotate(support.hit.point-(s.p+s.v*dt),-s.yaw-s.w.z*dt);
    }
    motion.grounded=bool(support);
    if(support) motion.support_id=support.body->entity_id;
    else motion.support_id.clear();
    motion.support_local_m=local;
    motion.support_velocity_mps=platform_velocity(support,dt);
    motion.departure_velocity_mps=base;
    motion.jumped=jumped;
    motion.stepped=stepped;
    motion.blocked_by=std::move(blocked);
    motion.applied_delta=b.p-start;
    motion.blocked_delta=desired-motion.applied_delta;
    motion.external_impulse_ns=impulse;
    motion.external_angular_impulse_nms=angular;
    motion.pushed_body_id=std::move(pushed);
    motion.push_work_j=work;
}

void CharacterMotion::write(J& c) const {
    c["grounded"]=grounded;
    auto& list=c["contacts"];
    list=J::array();
    for(auto& contact:contacts)
        list.push_back({{"phase",contact.phase},{"body_id",contact.body_id},{"entity_id",contact.entity_id},
            {"point_m",contact.point},{"normal",contact.normal},{"time_s",contact.time}});
    c["support_id"]=grounded?J(support_id):J(nullptr);
    c["support_local_m"]=support_local_m;
    c["support_velocity_mps"]=support_velocity_mps;
    c["departure_velocity_mps"]=departure_velocity_mps;
    c["jumped"]=jumped;
    c["stepped"]=stepped;
    c["blocked_by"]=blocked_by;
    c["applied_delta"]=applied_delta;
    c["blocked_delta"]=blocked_delta;
    c["external_impulse_ns"]=external_impulse_ns;
    c["external_angular_impulse_nms"]=external_angular_impulse_nms;
    c["pushed_body_id"]=pushed_body_id;
    c["energy"]={{"push_work_j",push_work_j}};
}

void character_move(Body& b,Bodies& all,V move,V gravity,CharacterMotion& motion) {
    advance_character(b,all,nullptr,move,gravity,0,motion);
}
void character(Body& b,Bodies& all,const J& input,V gravity,Tick tick) {
    static const J empty=J::object();
    const auto& intent=input.is_null()?empty:input;
    CharacterMotion motion;
    motion.grounded=b.control.value("grounded",false);
    advance_character(b,all,&intent,input_pair(intent,"move"),gravity,tick,motion);
    motion.write(b.control);
}
}
