#include "solver.hpp"
#include "ccd.hpp"
#include "rotation.hpp"
#include <map>
#include <set>
#include <numeric>
#include <tuple>

namespace b3d::physics {
namespace {
using Index = std::size_t;
using Pair = std::pair<Index,Index>;
using Cache = std::map<Pair,J>;
constexpr V zAxis{0,0,1};

double inverse_mass(const Body& b) { return b.dynamic() ? 1/b.mass : 0; }

// Explicit spatial boxes have a full inverse inertia, legacy boxes retain yaw.
V inverse_inertia(const Body& b, V moment) {
    if (!b.dynamic()) return {};
    if (b.spatial) return rotation::inverse(b,moment);
    if (b.kind != "sphere") return {0,0,moment.z/b.inertia.z};
    V m = rotate(moment,-b.yaw);
    return rotate({m.x/b.inertia.x,m.y/b.inertia.y,m.z/b.inertia.z},b.yaw);
}

void apply(Body& b, V point, V impulse) {
    if (!b.dynamic()) return;
    b.v += impulse/b.mass;
    b.w += inverse_inertia(b,cross(point-b.p,impulse));
}

double response(const Body& b, V point, V n) {
    V m = cross(point-b.p,n);
    return inverse_mass(b)+dot(m,inverse_inertia(b,m));
}

// Keep the stable report layout across ticks. Only the numeric values and
// membership change. Avoid reconstructing each island's nested objects.
void write_vector(J& value,V vector) {
    if (!value.is_array() || value.size()!=3) {
        value=vector;
        return;
    }
    auto& data=value.get_ref<J::array_t&>();
    data[0]=vector.x;
    data[1]=vector.y;
    data[2]=vector.z;
}

struct Totals {
    V linear,angular;
    double kinetic=0, rotation=0, gravity=0, wheels=0, spring=0;
    double total() const { return kinetic+rotation+gravity+wheels+spring; }
    void add(const Body& b,V g) {
        V mv=b.v*b.mass, iw=physics::rotation::momentum(b);
        linear += mv;
        angular += cross(b.p,mv)+iw;
        kinetic += .5*dot(b.v,mv);
        rotation += .5*dot(b.w,iw);
        gravity -= b.mass*dot(b.p,g);
        if (b.control.contains("energy")) {
            auto& e=b.control.at("energy");
            wheels += e.value("wheel_kinetic_j",0.);
            spring += e.value("elastic_j",0.);
        }
    }
    void report(J& out) const {
        write_vector(out["linear_momentum"],linear);
        write_vector(out["angular_momentum"],angular);
        out["translation_j"]=kinetic;
        out["rotation_j"]=rotation;
        out["gravity_j"]=gravity;
        out["wheels_j"]=wheels;
        out["elastic_j"]=spring;
        out["total_j"]=total();
    }
};

struct Ledger {
    V j,l,restraint,correction_angular;
    double work=0,platform=0,drive=0,brakes=0,damping=0,impact=0,sliding=0,correction=0,motor=0;
    bool coupled=false;
    void impulse(V point,V amount) { j+=amount; l+=cross(point,amount); }
    void controller(const J& data) {
        j+=data.value("external_impulse_ns",V{});
        l+=data.value("external_angular_impulse_nms",V{});
        restraint+=data.value("restraint_angular_impulse_nms",V{});
        if (data.contains("energy")) {
            auto& e=data.at("energy");
            work+=e.value("push_work_j",0.);
            platform+=e.value("platform_work_j",0.);
            drive+=e.value("drive_work_j",0.);
            brakes+=e.value("brake_loss_j",0.);
            damping+=e.value("damping_loss_j",0.);
            sliding+=e.value("sliding_loss_j",0.);
        }
    }
    void report(J& out,const Totals& a,const Totals& b) const {
        double input=work+platform+drive+motor,loss=impact+sliding+brakes+damping;
        a.report(out["before"]);
        b.report(out["after"]);
        write_vector(out["external_impulse_ns"],j);
        write_vector(out["external_angular_impulse_nms"],l);
        write_vector(out["restraint_angular_impulse_nms"],restraint);
        write_vector(out["correction_angular_delta_nms"],correction_angular);
        write_vector(out["linear_residual"],b.linear-a.linear-j);
        write_vector(out["angular_residual"],b.angular-a.angular-l);
        out["external_work_j"]=input;
        out["platform_work_j"]=platform;
        out["motor_work_j"]=motor;
        out["drive_work_j"]=drive;
        out["brake_loss_j"]=brakes;
        out["impact_loss_j"]=impact;
        out["damping_loss_j"]=damping;
        out["sliding_loss_j"]=sliding;
        out["dissipation_j"]=loss;
        out["coupled"]=coupled;
        out["correction_j"]=correction;
        out["residual_j"]=b.total()-a.total()-input+loss;
    }
};

struct Islands {
    std::vector<Index> parent;
    explicit Islands(Index n): parent(n) {std::iota(parent.begin(),parent.end(),Index{});}
    Index root(Index i) {
        while (i!=parent[i]) {parent[i]=parent[parent[i]]; i=parent[i];}
        return i;
    }
    void join(Index i,Index j) {
        i=root(i); j=root(j);
        parent[std::max(i,j)]=std::min(i,j);
    }
};

struct Row {
    Pair pair;
    Hit hit;
    V relative,tangent;
    double target=0,mu=0,normal=0,denom=0;
};

// Contact block backend.  The normal system is assembled per dynamic island.
// It has no cached factorization or impulses and never retries with PGS.
struct BlockMetrics {
    Index solves=0,factors=0,adds=0,removes=0,max_rows=0,rounds=0;
    double gap=0,cone=0,complementarity=0,slip=0,anchor=0,angular=0;
    void report(J& s) const {
        s.update({{"solver_id","block.ldlt.1"},{"solver_fallbacks",0},
            {"island_solves",solves},{"factorization_count",factors},
            {"active_add",adds},{"active_remove",removes},{"max_contact_rows",max_rows},
            {"solver_rounds",rounds},{"worst_gap_mps",gap},{"cone_excess_ns",cone},
            {"complementarity_j",complementarity},{"friction_residual_ns",slip},
            {"anchor_residual_mps",anchor},{"joint_residual_radps",angular}});
    }
};

struct Block {
    using Values=std::vector<double>;
    Bodies& bodies;
    BlockMetrics& metrics;
    Tick tick;
    double time;
    std::vector<Row*> rows;
    Values matrix;

    Block(Bodies& b,BlockMetrics& m,Tick t,double seconds):bodies(b),metrics(m),tick(t),time(seconds){}

    [[noreturn]] void fail(const char* cause,Index attempts) const {
        throw Error("EXECUTION_FAILED","Block contact solve not certified",
            {{"reason","PHYSICS_UNRESOLVED"},{"diagnostic",cause},{"solver_id","block.ldlt.1"},
             {"tick",tick},{"time_s",time},{"contact_rows",rows.size()},{"attempts",attempts}});
    }
    // J_i M^-1 J_j^T. Only common dynamic endpoints contribute. A shared
    // static support must not connect otherwise independent islands.
    double coupling(const Row& a,V x,const Row& b,V y) const {
        double w=0;
        for(Index i:{a.pair.first,a.pair.second}){
            if(i!=b.pair.first&&i!=b.pair.second) continue;
            const Body& body=bodies[i];
            if(!body.dynamic()) continue;
            V ma=cross(a.hit.point-body.p,x),mb=cross(b.hit.point-body.p,y);
            double k=inverse_mass(body)*dot(x,y)+dot(ma,inverse_inertia(body,mb));
            w+=(i==a.pair.first)==(i==b.pair.first)?k:-k;
        }
        return w;
    }
    void assemble(){
        Index n=rows.size();
        if(n>block_row_limit)
            throw Error("RESOURCE_EXHAUSTED","Too many contact rows in a single block",
                {{"tick",tick},{"solver_id","block.ldlt.1"},{"contact_rows",n},{"limit",block_row_limit}});
        std::sort(rows.begin(),rows.end(),[&](const Row* a,const Row* b){
            auto key=[&](const Row* r){
                return std::tie(bodies[r->pair.first].body_id,bodies[r->pair.second].body_id);
            };
            return key(a)<key(b);
        });
        ++metrics.solves;
        metrics.max_rows=std::max(metrics.max_rows,n);
        matrix.resize(n*n);
        for(Index i=0;i<n;++i) for(Index j=0;j<=i;++j){
            auto& a=*rows[i]; auto& b=*rows[j];
            double k=coupling(a,a.hit.normal,b,b.hit.normal);
            if(!std::isfinite(k)) fail("BLOCK_MATRIX",0);
            matrix[i*n+j]=matrix[j*n+i]=k;
        }
    }
    V relative(const Row& r) const {
        return bodies[r.pair.second].velocity(r.hit.point)-bodies[r.pair.first].velocity(r.hit.point);
    }
    void impulse(const Row& r,V j){
        apply(bodies[r.pair.first],r.hit.point,-j);
        apply(bodies[r.pair.second],r.hit.point,j);
    }
    // Solve the free principal system by unpivoted LDL^T. A non-positive
    // or ill-conditioned pivot is a failed proof, not an implicit soft spring.
    Values solve(const std::vector<Index>& free,const Values& rhs) const {
        const Index m=free.size(),n=rows.size();
        Values l(m*m),d(m),x(n);
        if(m==0) return x;
        ++metrics.factors;
        for(Index i=0;i<m;++i){
            double r=rhs[free[i]];
            for(Index j=0;j<=i;++j){
                double a=matrix[free[i]*n+free[j]],v=a;
                for(Index k=0;k<j;++k) v-=l[i*m+k]*d[k]*l[j*m+k];
                if(i==j){
                    if(!(v>1e-12*a)||!std::isfinite(v)) fail("BLOCK_RANK",metrics.factors);
                    d[i]=v;
                }else{
                    l[i*m+j]=v/d[j];
                    r-=l[i*m+j]*x[free[j]];
                }
            }
            x[free[i]]=r;
        }
        for(Index k=m;k>0;--k){
            Index i=k-1;
            double r=x[free[i]]/d[i];
            for(Index j=i+1;j<m;++j) r-=l[j*m+i]*x[free[j]];
            if(!std::isfinite(r)) fail("BLOCK_NUMERIC",metrics.factors);
            x[free[i]]=r;
        }
        return x;
    }
    void normal(int limit){
        const Index n=rows.size();
        Values rhs(n);
        std::vector<bool> active(n);
        for(Index i=0;i<n;++i){
            auto& r=*rows[i];
            // Remove only the current iterate's normal contribution.
            rhs[i]=r.target-dot(relative(r),r.hit.normal);
            for(Index j=0;j<n;++j) rhs[i]+=matrix[i*n+j]*rows[j]->normal;
            if(!std::isfinite(rhs[i])) fail("BLOCK_NUMERIC",0);
            active[i]=rhs[i]>0;
        }
        for(int attempt=0;attempt<limit;++attempt){
            std::vector<Index> free;
            for(Index i=0;i<n;++i) if(active[i]) free.push_back(i);
            auto x=solve(free,rhs);
            Index worst=n;
            double minimum=0;
            for(Index i:free) if(x[i]<minimum){minimum=x[i];worst=i;}
            if(worst<n){active[worst]=false;++metrics.removes;continue;}
            minimum=-1e-11;
            for(Index i=0;i<n;++i) if(!active[i]){
                double w=-rhs[i];
                for(Index j:free) w+=matrix[i*n+j]*x[j];
                if(w<minimum){minimum=w;worst=i;}
            }
            if(worst<n){active[worst]=true;++metrics.adds;continue;}
            for(Index i=0;i<n;++i){
                Row& r=*rows[i];
                impulse(r,r.hit.normal*(x[i]-r.normal));
                r.normal=x[i];
            }
            return;
        }
        fail("BLOCK_ACTIVE_SET_LIMIT",limit);
    }
    // Exact local tangential minimizer on the Coulomb disk. A radial clamp of
    // the unconstrained impulse is incorrect for anisotropic effective masses.
    V friction(const Row& r) const {
        const double radius=r.mu*r.normal;
        if(radius==0) return {};
        V n=r.hit.normal,t=unit(cross(std::abs(n.z)<.8?zAxis:V{1,0,0},n)),u=cross(n,t);
        double a=coupling(r,t,r,t),b=coupling(r,t,r,u),c=coupling(r,u,r,u);
        if(!std::isfinite(radius)||!(a*c-b*b>1e-12*a*c)) fail("BLOCK_FRICTION_RANK",0);
        V v=relative(r);
        double tx=dot(r.tangent,t),ty=dot(r.tangent,u);
        double x=a*tx+b*ty-dot(v,t),y=b*tx+c*ty-dot(v,u);
        auto candidate=[&](double shift){
            double den=(a+shift)*(c+shift)-b*b;
            return t*(((c+shift)*x-b*y)/den)+u*(((a+shift)*y-b*x)/den);
        };
        V optimum=candidate(0);
        if(!std::isfinite(norm(optimum))) fail("BLOCK_NUMERIC",0);
        if(norm(optimum)<=radius) return optimum;
        double lo=0,hi=std::hypot(x,y)/radius;
        if(!std::isfinite(hi)) fail("BLOCK_NUMERIC",0);
        for(int k=0;k<64;++k){
            double mid=lo+(hi-lo)*.5;
            if(norm(candidate(mid))>radius) lo=mid; else hi=mid;
        }
        return candidate(hi);
    }
    void tangents(){
        // Symmetric sweeps transmit sliding support in both directions even
        // if the moving base is the last body under stable ID ordering.
        auto update=[&](Row* r){
            V next=friction(*r);
            impulse(*r,next-r->tangent);
            r->tangent=next;
        };
        for(Row* r:rows) update(r);
        for(Index k=rows.size();k>1;--k) update(rows[k-2]);
    }
    void residual(BlockMetrics& error) const {
        for(const Row* r:rows){
            double gap=dot(relative(*r),r->hit.normal)-r->target;
            double slip=norm(friction(*r)-r->tangent);
            double cone=norm(r->tangent)-r->mu*r->normal;
            double product=std::abs(gap*r->normal);
            if(!std::isfinite(gap)||!std::isfinite(slip)||!std::isfinite(cone)||!std::isfinite(product))
                fail("BLOCK_NUMERIC",0);
            error.gap=std::max(error.gap,r->normal>1e-10?std::abs(gap):-gap);
            error.complementarity=std::max(error.complementarity,product);
            error.cone=std::max(error.cone,cone);
            error.slip=std::max(error.slip,slip);
        }
    }
};


struct Joint {
    Pair pair;
    V localA,localB,impulse;
    std::string kind;
    double initial=0,lo=0,hi=0,speed=0,torque=0,drive=0,stop=0;
};

// X 掃描使用整段軸軌跡的包圍半徑；不能只看旋轉前後的盒角。
double extent(const Body& b) {
    double r=std::max(norm(b.half),b.radius+b.half_height);
    for (auto& tri:b.triangles)
        for (V p:tri) r=std::max(r,norm(p));
    return norm(b.offset)+r+1e-8;
}

struct Step {
    Bodies& bodies;
    J& world;
    Tick tick;
    const Bodies& before;
    V gravity;
    int iterations,budget,limit;
    double threshold;
    bool reference,use_block;
    BlockMetrics block_metrics;
    Islands islands;
    std::vector<Ledger> entries;
    std::vector<Joint> joints;
    std::map<std::string,Index> ids;
    std::set<Index> active;
    Cache contacts,sensors;
    std::map<Pair,Index> published;
    std::set<Pair> solved_at_time;
    J events=J::array();
    Index candidates=0,passes=0,rotation_segments=0;
    double deepest=0,closing=0;
    Step(Bodies& b,J& w,Tick t,const Bodies& start):
        bodies(b),world(w),tick(t),before(start),gravity(w.value("gravity_mps2",V{0,0,-9.81})),
        iterations(w.value("iterations",128)),budget(w.value("budget",128)),
        limit(w.value("substeps",16)),threshold(w.value("bounce_threshold_mps",.2)),
        reference(w.value("backend","sweep")=="reference"),use_block(w.value("backend","sweep")=="block"),
        islands(b.size()),entries(b.size()) {
        for (Index i=0;i<b.size();++i) ids.emplace(b[i].body_id,i);
        for (auto& e:w["contacts"]) {
            auto& names=e.at("pair");
            auto p=Pair{lookup(names[0]),lookup(names[1])};
            (sensor(p)?sensors:contacts)[p]=e;
        }
        for (auto& j:w["joints"]) {
            Joint q{};
            q.pair={lookup(j.at("a")),lookup(j.at("b"))};
            auto [i,k]=q.pair;
            q.kind=j.at("kind");
            q.localA=j.value("anchor_a_m",V{});
            q.localB=j.value("anchor_b_m",V{});
            q.lo=j.value("min_rad",-1e30);
            q.hi=j.value("max_rad", 1e30);
            q.speed=j.value("motor_rad_s",0.);
            q.torque=j.value("max_torque_nm",0.);
            q.initial=j.value("reference_rad",b[k].yaw-b[i].yaw);
            if (i==k || (!b[i].dynamic()&&!b[k].dynamic()) || q.lo>q.hi || q.torque<0 ||
                (q.kind!="fixed"&&q.kind!="ball"&&q.kind!="hinge"))
                throw Error("INVALID_ARGUMENT","Invalid joint",j);
            j["reference_rad"]=q.initial;
            joints.push_back(q);
        }
    }

    Index lookup(const std::string& id) const {
        if (!ids.contains(id)) throw Error("INVALID_ARGUMENT","Unknown rigid body",{{"body_id",id}});
        return ids.at(id);
    }

    bool sensor(Pair p) const {
        return bodies[p.first].response=="sensor" || bodies[p.second].response=="sensor";
    }
    void connect(Pair p) {
        auto [i,k]=p;
        auto& a=bodies[i]; auto& b=bodies[k];
        if (a.dynamic()&&b.dynamic()) islands.join(i,k);
        else if (a.dynamic()&&(norm(b.v)+norm(b.w)>0)) active.insert(i);
        else if (b.dynamic()&&(norm(a.v)+norm(a.w)>0)) active.insert(k);
    }
    void wake() {
        std::set<Index> awake;
        for (Index i=0;i<bodies.size();++i) {
            auto& b=bodies[i];
            if (b.dynamic()&&(!b.sleeping||active.contains(i)||norm(b.v)+norm(b.w)>0))
                awake.insert(islands.root(i));
        }
        for (Index i=0;i<bodies.size();++i)
            if (awake.contains(islands.root(i))) bodies[i].sleeping=false;
    }

    std::vector<Pair> pairs(double seconds) {
        std::vector<Pair> result;
        std::vector<std::tuple<double,double,Index>> spans;
        for (Index i=0;i<bodies.size();++i) {
            auto& b=bodies[i];
            if (b.response=="query"||b.controller=="character") continue;
            double x=b.p.x,y=x+b.v.x*seconds,r=extent(b);
            spans.emplace_back(std::min(x,y)-r,std::max(x,y)+r,i);
        }
        if (!reference) std::sort(spans.begin(),spans.end());
        for (Index s=0;s<spans.size();++s) {
            for (Index t=s+1;t<spans.size();++t) {
                if (!reference&&std::get<0>(spans[t])>std::get<1>(spans[s])) break;
                auto i=std::get<2>(spans[s]),k=std::get<2>(spans[t]);
                if (bodies[i].body_id>bodies[k].body_id) std::swap(i,k);
                auto& a=bodies[i]; auto& b=bodies[k];
                if (filtered(a,b)||(!a.dynamic()&&!b.dynamic()&&!sensor({i,k}))) continue;
                ++candidates;
                result.emplace_back(i,k);
            }
        }
        std::sort(result.begin(),result.end());
        return result;
    }

    // A yaw restraint supplies a pure reaction couple on X and Y. Its work
    // is zero, but counting it is necessary for all three components of L.
    void restrain(Index i,V point,V impulse) {
        const auto& b=bodies[i];
        if (!b.dynamic() || b.kind=="sphere" || b.spatial) return;
        V reaction=cross(point-b.p,-impulse);
        reaction.z=0;
        entries[i].restraint+=reaction;
        entries[i].l+=reaction;
    }

    void forces(const J& intents) {
        for (auto& [p,e]:contacts) connect(p);
        for (auto& q:joints) {
            connect(q.pair);
            if (q.torque>0) {active.insert(q.pair.first); active.insert(q.pair.second);}
        }
        for (Index i=0;i<bodies.size();++i) {
            auto& b=bodies[i];
            if (b.controller=="vehicle") {
                entries[i].controller(b.control);
                for (auto& wheel:b.control.at("wheels")) {
                    if (!wheel.at("grounded").get<bool>()) continue;
                    for (Index k=0;k<bodies.size();++k) {
                        if (bodies[k].dynamic()&&wheel.at("support_id")==bodies[k].entity_id)
                            connect({i,k});
                    }
                }
            }
            if (b.controller=="character"&&b.control.contains("pushed_body_id")&&
                b.control["pushed_body_id"].is_string()&&b.control["pushed_body_id"]!="")
                entries[lookup(b.control["pushed_body_id"])].controller(b.control);
        }
        for (auto& intent:intents) {
            auto kind=intent.at("kind").get<std::string>();
            if (kind!="force"&&kind!="impulse") continue;
            for (Index i=0;i<bodies.size();++i) {
                auto& b=bodies[i];
                if (b.entity_id!=intent.at("entity_id").get<std::string>()) continue;
                if (!b.dynamic()) throw Error("INVALID_ARGUMENT","Force requires a dynamic body");
                V p=intent.value("point_m",b.p);
                V amount=intent.contains("vector")?intent.at("vector").get<V>():
                         intent.at(kind=="force"?"force_n":"impulse_ns").get<V>();
                if (kind=="force") amount*=dt;
                V v=b.velocity(p);
                apply(b,p,amount);
                entries[i].impulse(p,amount);
                restrain(i,p,amount);
                entries[i].work+=.5*dot(v+b.velocity(p),amount);
                active.insert(i);
            }
        }
        wake();
        for (Index i=0;i<bodies.size();++i) {
            auto& b=bodies[i];
            if (!b.dynamic()||b.sleeping) continue;
            b.v+=gravity*dt;
            entries[i].impulse(b.p,gravity*(dt*b.mass));
        }
    }
    J event(Pair p,const Hit& h,double t,V velocity) {
        auto& a=bodies[p.first]; auto& b=bodies[p.second];
        return {{"tick",tick},{"time_s",t},{"pair",{a.body_id,b.body_id}},
                {"material_ids",{a.material_id,b.material_id}},{"point_m",h.point},
                {"normal",h.normal},{"relative_velocity_mps",velocity},{"depth_m",h.depth},
                {"time_interval_s",{t-h.time+h.lo,t-h.time+h.hi}}};
    }

    void end(J e,double t,bool trigger) {
        e["kind"]=trigger?"trigger.exit":"contact.end";
        e["tick"]=tick;
        e["time_s"]=t;
        e["last_witness"]=true;
        e.erase("normal_impulse_ns"); e.erase("tangent_impulse_ns");
        events.push_back(std::move(e));
    }

    void trigger(Pair p,double from,double duration) {
        auto& a=bodies[p.first]; auto& b=bodies[p.second];
        auto hit=sweep(a,b,duration,budget,true);
        if (!hit) {
            if (sensors.contains(p)) {end(sensors.at(p),from,true); sensors.erase(p);}
            return;
        }
        if (!sensors.contains(p)) {
            auto e=event(p,*hit,from+hit->time,rotation::velocity_at(b,hit->point,hit->time)
                                              -rotation::velocity_at(a,hit->point,hit->time));
            e["kind"]="trigger.enter";
            sensors[p]=e; events.push_back(e);
        }
        // 反向掃掠確認瞬間穿越的退出時刻。
        Body x=a,y=b;
        for (auto* u:{&x,&y}) {
            u->p+=u->v*duration;
            if(u->spatial) u->reverse_from=duration;
            else u->yaw+=u->w.z*duration;
            u->v=-u->v; u->w=-u->w;
        }
        auto reverse=sweep(x,y,duration,budget,true);
        if (reverse&&reverse->time>0) {
            const double at=duration-reverse->time;
            auto e=event(p,*reverse,from+at,rotation::velocity_at(b,reverse->point,at)
                                            -rotation::velocity_at(a,reverse->point,at));
            e["time_interval_s"]={from+duration-reverse->hi,from+duration-reverse->lo};
            e["kind"]="trigger.exit";
            events.push_back(e);
            sensors.erase(p);
        }
    }

    Row contact(Pair p,const Hit& h) {
        auto& a=bodies[p.first]; auto& b=bodies[p.second];
        double mu=std::sqrt(a.friction*b.friction),e=std::min(a.restitution,b.restitution);
        for (auto& m:world["material_pairs"]) {
            if ((m.at("a")==a.material_id&&m.at("b")==b.material_id)||
                (m.at("a")==b.material_id&&m.at("b")==a.material_id)) {
                mu=m.value("friction",mu); e=m.value("restitution",e);
                if (!(mu>=0&&e>=0&&e<=1)) throw Error("INVALID_ARGUMENT","Invalid material pair",m);
                break;
            }
        }
        V v=b.velocity(h.point)-a.velocity(h.point);
        double speed=dot(v,h.normal);
        double bounce=!contacts.contains(p)&&!solved_at_time.contains(p)&&speed < -threshold?-e*speed:0;
        connect(p);
        deepest=std::max(deepest,h.depth);
        return {p,h,v,{},bounce,mu,0,response(a,h.point,h.normal)+response(b,h.point,h.normal)};
    }

    void project(Row& r,double relaxation) {
        auto& a=bodies[r.pair.first]; auto& b=bodies[r.pair.second];
        V n=r.hit.normal, p=r.hit.point;
        double old=r.normal;
        r.normal=std::max(0.,old+relaxation*(r.target-dot(b.velocity(p)-a.velocity(p),n))/r.denom);
        V delta=n*(r.normal-old);
        apply(a,p,-delta); apply(b,p,delta);
        V v=b.velocity(p)-a.velocity(p);
        V slip=v-n*dot(v,n);
        V value=r.tangent;
        if (norm(slip)>1e-14) {
            V axis=unit(slip);
            value-=slip/(response(a,p,axis)+response(b,p,axis));
        }
        if (norm(value)>r.mu*r.normal) value=unit(value)*(r.mu*r.normal);
        apply(a,p,r.tangent-value); apply(b,p,value-r.tangent);
        r.tangent=value;
    }

    void boundary(Pair pair,V p,V impulse,V torque={}) {
        auto [i,k]=pair;
        auto& a=bodies[i]; auto& b=bodies[k];
        if (a.dynamic()==b.dynamic()) return;
        auto& ext=a.dynamic()?b:a;
        auto& ledger=entries[a.dynamic()?i:k];
        if (a.dynamic()) {impulse=-impulse; torque=-torque;}
        ledger.impulse(p,impulse);
        ledger.l+=torque;
        ledger.platform+=dot(ext.velocity(p),impulse)+dot(ext.w,torque);
    }

    void joint(Joint& q,double seconds) {
        auto& a=bodies[q.pair.first]; auto& b=bodies[q.pair.second];
        V pa=a.p+rotate(q.localA,a.yaw),pb=b.p+rotate(q.localB,b.yaw);
        for (V n:std::array<V,3>{V{1,0,0},V{0,1,0},zAxis}) {
            auto v=dot(b.velocity(pb)-a.velocity(pa),n);
            V j=n*(-v/(response(a,pa,n)+response(b,pb,n)));
            apply(a,pa,-j); apply(b,pb,j); q.impulse+=j;
        }
        if (q.kind=="ball") return;
        double ia=inverse_inertia(a,zAxis).z, ib=inverse_inertia(b,zAxis).z;
        double speed=b.w.z-a.w.z;
        double maxMotor=q.torque*dt;
        double drive=std::clamp(q.drive+(q.speed-speed)/(ia+ib),-maxMotor,maxMotor)-q.drive;
        q.drive+=drive;
        auto& ledger=entries[a.dynamic()?q.pair.first:q.pair.second];
        ledger.motor+=drive*(speed+.5*(ia+ib)*drive);
        speed+=drive*(ia+ib);
        double angle=b.yaw-a.yaw-q.initial;
        double target=0;
        if (q.kind=="hinge") target=std::clamp(speed,(q.lo-angle)/seconds,(q.hi-angle)/seconds);
        double stop=(target-speed)/(ia+ib);
        q.stop+=stop;
        a.w.z-=ia*(drive+stop); b.w.z+=ib*(drive+stop);
    }

    void account(Row& r,double time,bool coupled) {
        auto [i,k]=r.pair;
        auto& a=bodies[i]; auto& b=bodies[k];
        auto& ledger=entries[a.dynamic()?i:k];
        V n=r.hit.normal, p=r.hit.point;
        V after=b.velocity(p)-a.velocity(p);
        closing=std::max(closing,-dot(after,n));
        V impulse=n*r.normal+r.tangent;
        restrain(i,p,-impulse);
        restrain(k,p,impulse);
        boundary(r.pair,p,impulse);
        // 只有孤立碰撞可套用單一有效質量的解析耗散。
        if (coupled) ledger.coupled=true;
        else {
            double u=std::min(0.,dot(r.relative,n));
            ledger.impact+=std::max(0.,(u*u-r.target*r.target)/(2*r.denom));
            ledger.sliding+=std::max(0.,-.5*dot(r.relative+after,r.tangent));
        }
        if (published.contains(r.pair)) {
            auto& prev=events[published.at(r.pair)];
            prev["normal_impulse_ns"]=prev.at("normal_impulse_ns").get<double>()+r.normal;
            prev["tangent_impulse_ns"]=prev.at("tangent_impulse_ns").get<V>()+r.tangent;
            contacts[r.pair]=prev;
        } else {
            auto e=event(r.pair,r.hit,time,r.relative);
            e["kind"]=contacts.contains(r.pair)?"contact.persist":"contact.begin";
            e["normal_impulse_ns"]=r.normal;
            e["tangent_impulse_ns"]=r.tangent;
            e["restitution_target_mps"]=r.target;
            published[r.pair]=events.size();
            contacts[r.pair]=e; events.push_back(e);
        }
    }

    // Compare one impulse solve at a fixed configuration. Gravity, wheels,
    // and continuous integration are outside this instantaneous exchange.
    struct Exchange {
        double initial=0,final=0,prior_work=0,work=0;
    };
    double rigid_kinetic(const Body& b) const {
        const V s=b.local_vector(b.w);
        return .5*(b.mass*dot(b.v,b.v)+s.x*s.x*b.inertia.x+s.y*s.y*b.inertia.y+s.z*s.z*b.inertia.z);
    }
    void guard(Index root,double time,const char* phase,const Exchange& e) {
        double work=e.work-e.prior_work;
        double gain=e.final-e.initial-work;
        double allowed=1e-6+1e-4*(e.initial+std::abs(work));
        if (std::isfinite(gain)&&std::isfinite(allowed)&&gain<=allowed) return;
        J names=J::array();
        for (Index i=0;i<bodies.size();++i)
            if (bodies[i].dynamic()&&islands.root(i)==root) names.push_back(bodies[i].body_id);
        throw Error("EXECUTION_FAILED","Unexplained mechanical energy gain",
                    {{"reason","PHYSICS_UNRESOLVED"},{"diagnostic","ENERGY_GAIN"},{"phase",phase},
                     {"tick",tick},{"time_s",time},{"members",names},{"gain_j",gain},{"limit_j",allowed},
                     {"external_work_j",work},{"before_j",e.initial},{"after_j",e.final}});
    }
    void correct(Pair pair,V da,V db,double time) {
        auto [i,k]=pair;
        auto& a=bodies[i]; auto& b=bodies[k];
        auto index=a.dynamic()?i:k;
        auto& ledger=entries[index];
        double potential=-dot(da*a.mass+db*b.mass,gravity);
        // Projection may not draw energy from other impacts or other islands.
        if (potential>0) {
            double kinetic=(a.dynamic()?rigid_kinetic(a):0)+(b.dynamic()?rigid_kinetic(b):0);
            guard(islands.root(index),time,"projection",{kinetic,kinetic+potential});
        }
        ledger.correction+=potential;
        ledger.correction_angular+=cross(da,a.v*a.mass)+cross(db,b.v*b.mass);
        a.p+=da; b.p+=db;
    }

    void solve_blocks(std::vector<Row>& rows,double time) {
        if(rows.empty()&&joints.empty()) return;
        std::map<Index,Block> blocks;
        for(auto& r:rows){
            auto [i,k]=r.pair;
            Index root=islands.root(bodies[i].dynamic()?i:k);
            auto pos=blocks.try_emplace(root,bodies,block_metrics,tick,time).first;
            pos->second.rows.push_back(&r);
            solved_at_time.insert(r.pair);
        }
        for(auto& [root,block]:blocks) block.assemble();
        const double seconds=time<dt?dt-time:dt;
        for(int n=0;n<iterations;++n){
            ++block_metrics.rounds;
            for(auto& [root,block]:blocks){
                block.normal(iterations);
                block.tangents();
            }
            // Joint equations are common to both solvers. Check all rows
            // again after the joint pass, including coupled normal/slip rows.
            for(auto& q:joints) joint(q,seconds);
            BlockMetrics error;
            for(const auto& [root,block]:blocks) block.residual(error);
            for(const auto& q:joints){
                const auto& a=bodies[q.pair.first];const auto& b=bodies[q.pair.second];
                V pa=a.p+rotate(q.localA,a.yaw),pb=b.p+rotate(q.localB,b.yaw);
                error.anchor=std::max(error.anchor,norm(b.velocity(pb)-a.velocity(pa)));
                if(q.kind=="ball") continue;
                double speed=b.w.z-a.w.z,angle=b.yaw-a.yaw-q.initial;
                double k=inverse_inertia(a,zAxis).z+inverse_inertia(b,zAxis).z;
                double limit_motor=q.torque*dt;
                double drive=std::clamp(q.drive+(q.speed-speed)/k,-limit_motor,limit_motor);
                double trial=speed+(drive-q.drive)*k;
                double allowed=q.kind=="fixed"?0:std::clamp(trial,(q.lo-angle)/seconds,(q.hi-angle)/seconds);
                if(!std::isfinite(allowed)||!std::isfinite(speed))
                    throw Error("EXECUTION_FAILED","Invalid joint state",{{"reason","PHYSICS_UNRESOLVED"}});
                error.angular=std::max(error.angular,std::abs(speed-allowed));
            }
            if(error.gap<=1e-9&&error.complementarity<=1e-8&&error.cone<=1e-10&&
               error.slip<=1e-9&&error.anchor<=1e-9&&error.angular<=1e-9){
                block_metrics.gap=std::max(block_metrics.gap,error.gap);
                block_metrics.cone=std::max(block_metrics.cone,error.cone);
                block_metrics.complementarity=std::max(block_metrics.complementarity,error.complementarity);
                block_metrics.slip=std::max(block_metrics.slip,error.slip);
                block_metrics.anchor=std::max(block_metrics.anchor,error.anchor);
                block_metrics.angular=std::max(block_metrics.angular,error.angular);
                return;
            }
            if(n+1==iterations){
                J details={{"reason","PHYSICS_UNRESOLVED"},{"diagnostic","BLOCK_RESIDUAL"},
                           {"tick",tick},{"time_s",time},{"remaining_budget",0}};
                error.solves=block_metrics.solves; error.factors=block_metrics.factors;
                error.adds=block_metrics.adds; error.removes=block_metrics.removes;
                error.max_rows=block_metrics.max_rows; error.rounds=block_metrics.rounds;
                error.report(details);
                throw Error("EXECUTION_FAILED","Unconverged block contact solve",details);
            }
        }
    }


    void resolve(const std::map<Pair,Hit>& hits,double time,bool warm) {
        std::vector<Row> rows;
        for (auto& [p,h]:hits) rows.push_back(contact(p,h));
        for (auto it=contacts.begin();it!=contacts.end();) {
            if (!hits.contains(it->first)) {
                end(it->second,time,false); published.erase(it->first); it=contacts.erase(it);
            } else ++it;
        }
        wake();
        std::map<Index,int> counts;
        auto group=[&](Pair p){return islands.root(bodies[p.first].dynamic()?p.first:p.second);};
        for (auto& r:rows) ++counts[group(r.pair)];
        for (auto& q:joints) {++counts[group(q.pair)];q.impulse={};q.stop=0;}
        std::map<Index,Exchange> exchanges;
        for (Index i=0;i<bodies.size();++i) {
            if (!bodies[i].dynamic()) continue;
            auto root=islands.root(i);
            if (!counts.contains(root)) continue;
            auto& e=exchanges[root];
            e.initial+=rigid_kinetic(bodies[i]);
            e.prior_work+=entries[i].platform+entries[i].motor;
        }
        std::vector<double> initial;
        for (auto& q:joints) initial.push_back(q.drive);
        if (use_block) solve_blocks(rows,time);
        else {
            // Only reuse supporting impulses. Never warm start from restitution.
            if (warm) for (auto& r:rows) {
                if (!contacts.contains(r.pair)||counts[group(r.pair)]<=1) continue;
                auto& a=bodies[r.pair.first]; auto& b=bodies[r.pair.second];
                if ((!a.dynamic()||a.sleeping)&&(!b.dynamic()||b.sleeping)) continue;
                auto& cached=contacts.at(r.pair);
                if (cached.at("restitution_target_mps")!=0 ||
                    dot(cached.at("normal").get<V>(),r.hit.normal)<.999) continue;
                r.normal=cached.at("normal_impulse_ns").get<double>();
                V impulse=r.hit.normal*r.normal;
                apply(a,r.hit.point,-impulse);
                apply(b,r.hit.point, impulse);
            }
            // Projected SOR accelerates coupled resting contacts without spending
            // extra sweeps. Start and finish with ordinary projection, and never
            // over-relax restitution rows or motorized/joint islands.
            std::set<Index> ordinary;
            for (const auto& q:joints) ordinary.insert(group(q.pair));
            for (const auto& r:rows) if (r.target>0) ordinary.insert(group(r.pair));
            std::vector<double> factors;
            for (const auto& r:rows) {
                auto root=group(r.pair);
                factors.push_back(counts.at(root)>1&&!ordinary.contains(root)?1.6:1.);
                solved_at_time.insert(r.pair);
            }
            for (int n=0;n<iterations;++n) {
                for (Index x=0;x<rows.size();++x)
                    project(rows[x],n>=4&&n+4<iterations?factors[x]:1.);
                for (auto& q:joints) joint(q,time<dt?dt-time:dt);
            }
        }
        for (auto& r:rows) account(r,time,counts[group(r.pair)]>1);
        for (Index x=0;x<joints.size();++x) {
            auto& q=joints[x];
            auto& a=bodies[q.pair.first]; auto& b=bodies[q.pair.second];
            V pa=a.p+rotate(q.localA,a.yaw),pb=b.p+rotate(q.localB,b.yaw);
            restrain(q.pair.first,pa,-q.impulse);
            restrain(q.pair.second,pb,q.impulse);
            boundary(q.pair,a.dynamic()?pb:pa,q.impulse,zAxis*(q.drive-initial[x]+q.stop));
        }
        for (Index i=0;i<bodies.size();++i) {
            if (!bodies[i].dynamic()) continue;
            auto root=islands.root(i);
            if (!counts.contains(root)) continue;
            auto& e=exchanges.at(root);
            e.final+=rigid_kinetic(bodies[i]);
            e.work+=entries[i].platform+entries[i].motor;
        }
        for (auto& [root,e]:exchanges) guard(root,time,"impulse",e);
        for (const auto& r:rows) {
            if (r.hit.depth<=1e-8) continue;
            auto& a=bodies[r.pair.first]; auto& b=bodies[r.pair.second];
            double correction=(r.hit.depth-1e-8)/(inverse_mass(a)+inverse_mass(b));
            correct(r.pair,-r.hit.normal*(correction*inverse_mass(a)),r.hit.normal*(correction*inverse_mass(b)),time);
        }
    }

    void impacts(std::map<Pair,Hit>& hits,double time) {
        auto speed=[&](Pair p,const Hit& h) {
            return dot(bodies[p.second].velocity(h.point)-bodies[p.first].velocity(h.point),h.normal);
        };
        solved_at_time.clear();
        bool warm=time==0;
        for (;;) {
            std::map<Pair,Hit> active_hits,deferred;
            for (const auto& [p,h]:hits) {
                // A separating, unpenetrated pair is not a support. Include
                // zero normal speed rows so resting stacks still solve jointly.
                if (h.depth<=1e-8&&speed(p,h)>1e-10) deferred.emplace(p,h);
                else active_hits.emplace(p,h);
            }
            resolve(active_hits,time,warm);
            warm=false;
            bool repeat=false;
            for (auto& [p,h]:deferred) if (speed(p,h)<-1e-10) {repeat=true;break;}
            if (!repeat) return;
            if (++passes>=static_cast<Index>(limit))
                throw Error("EXECUTION_FAILED","Same-time impact budget exhausted",
                            {{"reason","PHYSICS_UNRESOLVED"},{"tick",tick},{"interval_s",{time,time}},
                             {"remaining_budget",0},{"substeps",passes}});
            hits.clear();
            for (Pair p:pairs(0)) {
                if (sensor(p)) continue;
                if (auto hit=sweep(bodies[p.first],bodies[p.second],0,budget,true)) hits[p]=*hit;
            }
        }
    }
    void enforce_joints() {
        for (Index x=0;x<joints.size();++x) {
            auto& q=joints[x];
            auto& a=bodies[q.pair.first]; auto& b=bodies[q.pair.second];
            double angle=b.yaw-a.yaw-q.initial;
            if (q.kind!="ball") {
                double target=q.kind=="fixed"?0:std::clamp(angle,q.lo,q.hi);
                double ia=inverse_inertia(a,zAxis).z,ib=inverse_inertia(b,zAxis).z;
                double gap=(target-angle)/(ia+ib);
                a.yaw-=ia*gap; b.yaw+=ib*gap;
            }
            V pa=a.p+rotate(q.localA,a.yaw),pb=b.p+rotate(q.localB,b.yaw);
            V delta=(pb-pa)/(inverse_mass(a)+inverse_mass(b));
            V da=delta*inverse_mass(a),db=-delta*inverse_mass(b);
            correct(q.pair,da,db,dt);
            auto& output=world["joints"][x];
            output["angle_rad"]=b.yaw-a.yaw-q.initial;
            output["motor_impulse_nms"]=q.drive;
            output["limit_impulse_nms"]=q.stop;
            output["anchor_impulse_ns"]=q.impulse;
        }
    }

    void run(const J& intents) {
        forces(intents);
        double time=0;
        std::map<Pair,Hit> hits;
        for (Pair p:pairs(0)) {
            if (sensor(p)) continue;
            if (auto hit=sweep(bodies[p.first],bodies[p.second],0,budget,true)) hits[p]=*hit;
        }
        while (true) {
            impacts(hits,time);
            for (const auto& b:bodies) require_spin(b);
            if (time>=dt) break;
            bool impacted=false;
            do {
                const double remaining=dt-time;
                double left=remaining;
                for(const auto& body:bodies) {
                    const double bound=rotation::precession_bound(body);
                    if(!(bound*remaining<=4096*.004)) rotation::unresolved(body,remaining);
                    if(bound*remaining>.004) left=std::min(left,.004/bound);
                }
                if(left<remaining&&++rotation_segments>4096)
                    throw Error("EXECUTION_FAILED","Free-top segment limit exhausted",
                                {{"reason","PHYSICS_UNRESOLVED"},{"diagnostic","ROTATION_BUDGET"},
                                 {"interval_s",{time,dt}},{"remaining_budget",0}});
                double travel=left;
                std::map<Pair,Hit> next;
                auto candidatesNow=pairs(left);
                for (Pair p:candidatesNow) {
                    auto& a=bodies[p.first]; auto& b=bodies[p.second];
                    if (sensor(p)) continue;
                    if (hits.contains(p)&&a.w.z==0&&b.w.z==0&&(!a.spatial||!norm(a.w))&&(!b.spatial||!norm(b.w))) continue;
                    auto h=sweep(a,b,left,budget,false);
                    if (!h||h->time>travel) continue;
                    if (h->time<travel) {next.clear();travel=h->time;}
                    next[p]=*h;
                }
                if(!next.empty()||left==remaining) ++passes;
                if (!next.empty()&&(passes>static_cast<Index>(limit)||travel<=0)) {
                    auto p=next.begin()->first;
                    throw Error("EXECUTION_FAILED","Unresolved rigid body motion",
                        {{"reason","PHYSICS_UNRESOLVED"},{"pair",{bodies[p.first].body_id,bodies[p.second].body_id}},
                         {"interval_s",{time,time+travel}},{"remaining_budget",0},{"substeps",passes}});
                }
                for (Pair p:candidatesNow) if (sensor(p)) trigger(p,time,travel);
                for (auto& b:bodies) {
                    if (b.controller=="character"||b.mode=="static"||b.sleeping) continue;
                    rotation::advance(b,travel);
                }
                time=travel==remaining?dt:time+travel;
                if (next.empty()) continue;
                impacted=true;
                hits=std::move(next);
                // 最早時刻重新取證，將同時命中及仍在接觸的支撐一併解算。
                for (Pair p:pairs(0)) {
                    if (sensor(p)||hits.contains(p)) continue;
                    if (auto h=sweep(bodies[p.first],bodies[p.second],0,budget,true)) hits[p]=*h;
                }
            } while(!impacted&&time<dt);
            if(!impacted) break;
        }
        enforce_joints();
        sleep();
        report();
    }

    void sleep() {
        auto& quiet=world["quiet_ticks"];
        if (quiet.is_null()) quiet=J::object();
        std::map<Index,unsigned> age;
        for (Index i=0;i<bodies.size();++i) {
            auto& b=bodies[i];
            if (!b.dynamic()) continue;
            auto root=islands.root(i);
            unsigned value=std::min(60u,quiet.value(b.body_id,0u)+1);
            if (!b.settings.value("sleep_enabled",true)||active.contains(i)||
                norm(b.v)+norm(b.w)>1e-3) value=0;
            if (!age.contains(root)||value<age[root]) age[root]=value;
        }
        for (Index i=0;i<bodies.size();++i) {
            auto& b=bodies[i];
            if (!b.dynamic()) continue;
            auto count=age.at(islands.root(i));
            quiet[b.body_id]=count;
            b.sleeping=count>=60;
            if (b.sleeping) {b.v={}; b.w={};}
        }
    }

    void report() {
        std::stable_sort(events.begin(),events.end(),[](const J& a,const J& b){
            return a.at("time_s")<b.at("time_s");
        });
        for (Index i=0;i<events.size();++i)
            events[i]["event_id"]="physics/"+std::to_string(tick)+"/"+std::to_string(i);
        world["events"]=std::move(events);
        auto& cache=world["contacts"]=J::array();
        for (auto& [p,e]:contacts) cache.push_back(e);
        for (auto& [p,e]:sensors) cache.push_back(e);
        world["stats"]={{"candidate_pairs",candidates},{"substeps",passes},
                        {"max_penetration_m",deepest},{"closing_residual_mps",closing},
                        {"bounce_threshold_mps",threshold}};
        if(use_block) block_metrics.report(world["stats"]);
        if(rotation_segments) world["stats"]["free_top_splits"]=rotation_segments;
        struct Group {
            Totals start,finish;
            Ledger ledger;
            J members=J::array();
        };
        std::map<Index,Group> groups;
        Group total;
        for (Index i=0;i<bodies.size();++i) {
            auto& b=bodies[i];
            if (!b.dynamic()) continue;
            auto& group=groups[islands.root(i)];
            group.members.push_back(b.body_id);
            for (auto* m:{&total,&group}) {
                m->start.add(before[i],gravity);
                m->finish.add(b,gravity);
                auto& e=entries[i]; auto& s=m->ledger;
                s.restraint+=e.restraint; s.correction_angular+=e.correction_angular;
                s.j+=e.j; s.l+=e.l; s.work+=e.work; s.platform+=e.platform; s.motor+=e.motor;
                s.drive+=e.drive; s.brakes+=e.brakes; s.damping+=e.damping; s.impact+=e.impact;
                s.sliding+=e.sliding; s.correction+=e.correction; s.coupled|=e.coupled;
            }
        }
        auto& energy=world["energy"];
        total.ledger.report(energy,total.start,total.finish);
        auto& reports=energy["islands"];
        if(!reports.is_array()) reports=J::array();
        auto& rows=reports.get_ref<J::array_t&>();
        rows.resize(groups.size());
        Index offset=0;
        for (auto& [index,m]:groups) {
            auto& item=rows[offset++];
            m.ledger.report(item,m.start,m.finish);
            item["members"]=std::move(m.members);
        }
    }
};
}

void solve(Bodies& all,J& world,const J& intents,Tick tick,const Bodies& before) {
    Step(all,world,tick,before).run(intents);
}
}
