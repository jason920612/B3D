#include "common.hpp"
#include "physics/world.hpp"
#ifdef B3D_HAS_PHYSICS
#include "physics/ccd.hpp"
#endif
#include <map>
#include <iterator>
#include <numbers>
#include <set>

namespace b3d::effects {
namespace {
using Vec = physics::V;
using Matrix = std::array<Vec,3>;
using Names = std::vector<std::string>;

void check(bool ok, const std::string& field) {
    if(!ok) throw Error("INVALID_ARGUMENT","Invalid fracture input",{{"field",field}});
}
void bounded(Vec v,const std::string& field) {
    check(norm(v)<=1e6,field);
}
J plank(std::string id, double x) {
    return {{"fragment_id",id},{"position",Vec{x,0,0}},{"half",Vec{.5,.1,1}},{"mass_kg",1.}};
}
J box(std::string id,Vec p,Vec h) {
    return {{"id",id},{"min",p-h},{"max",p+h}};
}

// 固定慣性原點，分別從剛性組件與解連後的子體重建帳目。
struct Moment {
    double mass=0, kinetic=0;
    Vec first{}, linear{}, angular{};
    Matrix inertia{};
    void add(double m,Vec center,Vec v,Vec omega,const Matrix& local) {
        mass+=m;
        first+=m*center;
        linear+=m*v;
        Vec spin{};
        for(int i=0;i<3;++i) {
            spin[i]=dot(local[i],omega);
            for(int j=0;j<3;++j)
                inertia[i][j]+=local[i][j]+m*((i==j?dot(center,center):0)-center[i]*center[j]);
        }
        angular+=cross(center,m*v)+spin;
        kinetic+=.5*(m*dot(v,v)+dot(spin,omega));
    }
    Vec center() const { return first/mass; }
    Matrix local() const {
        Vec c=center();
        Matrix result=inertia;
        for(int i=0;i<3;++i)
            for(int j=0;j<3;++j)
                result[i][j]-=mass*((i==j?dot(c,c):0)-c[i]*c[j]);
        return result;
    }
    J summary() const {
        return {{"mass_kg",mass},{"center",center()},{"inertia",local()},
                {"linear_momentum",linear},{"angular_momentum",angular},{"kinetic_j",kinetic}};
    }
};

// 以有序圖遍歷決定每個子體歸屬。任何單一載荷觸及多片時，只建立一份能量帳。
J rebuild(J& s) {
    auto& parts=s.at("fragments");
    std::map<std::string,Names> graph;
    Vec origin=s.at("center"), v=s.at("velocity"), w=s.at("omega");
    J shells=J::array();
    for(auto& [id,p]:parts.items()) {
        graph[id];
        shells.push_back(box(id,p.at("position"),p.at("half")));
    }
    for(auto& [id,b]:s.at("bonds").items()) {
        if(b.at("broken").get<bool>()) continue;
        std::string a=b.at("a"), z=b.at("b");
        graph[a].push_back(z);
        graph[z].push_back(a);
        if(!b.at("bridge").is_null()) shells.push_back(b.at("bridge"));
    }
    Moment total;
    J bodies=J::object();
    while(!graph.empty()) {
        std::set<std::string> todo{graph.begin()->first};
        Names ids;
        Moment group;
        while(!todo.empty()) {
            std::string id=*todo.begin();
            todo.erase(todo.begin());
            auto it=graph.find(id);
            if(it==graph.end()) continue;
            ids.push_back(id);
            todo.insert(it->second.begin(),it->second.end());
            graph.erase(it);
            auto& p=parts.at(id);
            Vec c=p.at("position");
            group.add(p.at("mass_kg"),c-origin,{}, {},p.at("inertia"));
        }
        Vec c=origin+group.center(), speed=v+cross(w,c-origin);
        auto local=group.local();
        total.add(group.mass,c,speed,w,local);
        std::string body=s.at("entity_id").get<std::string>();
        if(ids.size()!=parts.size()) {
            body+="/"+ids.front()+"/"+std::to_string(s.at("geometry_version").get<int>());
            if(s.contains("bodies")) {
                const auto old=parts.at(ids.front()).at("body_id").get<std::string>();
                if(s.at("bodies").at(old).at("fragments")==ids) body=old;
            }
        }
        bodies[body]={{"fragments",ids},{"position",c},{"mass_kg",group.mass},{"inertia",local},
                      {"velocity",speed},{"omega",w}};
        for(auto& id:ids) parts[id]["body_id"]=body;
    }
    for(auto& shell:shells) {
        std::string id=shell.at("id");
        if(!parts.contains(id)) id=s.at("bonds").at(id).at("a").get<std::string>();
        shell["body_id"]=parts.at(id).at("body_id");
    }
    for(auto& contact:s.at("contacts")) contact["body_id"]=parts.at(contact.at("fragment_id").get<std::string>()).at("body_id");
    for(auto& [id,support]:s.at("supports").items())
        support["body_id"]=parts.at(support.at("fragment_id").get<std::string>()).at("body_id");
    s["shells"]=shells;
    s["bodies"]=bodies;
    s["balance"]=total.summary();
    return s.at("balance");
}

// 固定快照的 +Y 盒掃掠，對每一殼求 Minkowski 擴張後的最早進入比例。
void survey(J& s) {
    J results=J::array();
    for(auto& q:s.at("probes")) {
        Vec start=q.at("start"), half=q.at("half");
        double distance=q.at("distance");
        bounded(start,"start");
        bounded(half,"half");
        check(half.x>0&&half.y>0&&half.z>0&&distance>0&&distance<=1e6,"probe");
        J result={{"id",q.at("id")},{"blocked",false}};
        double first=2.;
        for(auto& shell:s.at("shells")) {
            Vec lo=shell.at("min"), hi=shell.at("max");
            Vec a=lo-half,b=hi+half;
            double t=std::max(0.,(a.y-start.y)/distance);
            bool hit=start.x>=a.x&&start.x<=b.x&&start.z>=a.z&&start.z<=b.z&&start.y<=b.y&&t<=1.;
#ifdef B3D_HAS_PHYSICS
            physics::Body probe,target;
            probe.p=start;
            probe.half=half;
            probe.body_id="probe";
            probe.v={0,distance,0};
            target.body_id=shell.at("body_id").get<std::string>();
            target.p=(lo+hi)*.5;
            target.half=(hi-lo)*.5;
            if(shell.contains("shape")) {
                target.kind=shell.at("shape");
                target.half=shell.at("half").get<Vec>();
                target.radius=target.half.x;
                target.yaw=shell.at("yaw_rad");
            }
            auto reference=physics::sweep(probe,target,1.,128,true);
            if(shell.contains("shape")) {
                // 移動殼的 AABB 僅供廣相，球及旋轉盒以真實形狀查詢。
                hit=reference.has_value();
                if(hit) t=reference->time;
            } else if(hit!=reference.has_value()||(hit&&std::abs(t-reference->time)>1e-7))
                throw Error("EXECUTION_FAILED","Fracture sweep mismatch",{{"probe",q},{"shell",shell},{"fraction",t}});
            result["m9_verified"]=true;
#endif
            if(hit&&t<first) {
                first=t;
                result["fraction"]=t;
                result["blocked"]=true;
                result["shell_id"]=shell.at("id");
                result["body_id"]=shell.at("body_id");
            }
        }
        results.push_back(result);
    }
    s["sweeps"]=results;
}

J bounds(const J& shells) {
    Vec lo=shells.at(0).at("min"),hi=shells.at(0).at("max");
    for(auto& shell:shells) {
        Vec a=shell.at("min"), b=shell.at("max");
        for(int i=0;i<3;++i) {
            lo[i]=std::min(lo[i],a[i]);
            hi[i]=std::max(hi[i],b[i]);
        }
    }
    return {{"min",lo},{"max",hi}};
}
#ifdef B3D_HAS_PHYSICS
// 碎片保持原本的質量與慣量。固定片在 M9 是靜態邊界，在整體帳仍是有質量的成員。
bool anchored(const J& s,const std::string& id) {
    for(auto& a:s.at("supports")) if(a.at("fragment_id")==id) return true;
    return false;
}

void fields(const J& j,const std::set<std::string>& keys) {
    check(j.is_object(),"debris");
    for(auto& [k,v]:j.items()) check(keys.contains(k),"debris."+k);
}

J start_debris(const J& s) {
    const auto& d=s.at("debris");
    fields(d,{"walls","gravity_mps2","friction","restitution"});
    const double mu=d.value("friction",0.),e=d.value("restitution",0.);
    check(mu>=0&&mu<=1e6&&e>=0&&e<=1,"debris.material");
    const Vec g=d.value("gravity_mps2",Vec{});
    bounded(g,"debris.gravity_mps2");
    J data=J::array();
    std::map<std::string,std::string> fragments;
    for(auto& [id,p]:s.at("fragments").items()) {
        const std::string key=p.at("body_id");
        const auto& b=s.at("bodies").at(key);
        bool pin=anchored(s,id);
        if(pin&&(norm(b.at("velocity").get<Vec>())!=0||norm(b.at("omega").get<Vec>())!=0))
            throw Error("CAPABILITY_UNAVAILABLE","A supported fragment must be initially at rest");
        J shape={{"kind","box"},{"half_m",p.at("half")}};
        if(p.contains("radius_m")) shape={{"kind","sphere"},{"radius_m",p.at("radius_m")}};
        data.push_back({{"entity_id",id},{"body_id",key},{"mode",pin?"static":"dynamic"},
            {"material_id",s.at("material")},{"mass_kg",p.at("mass_kg")},{"shape",shape},
            {"friction",mu},{"restitution",e},{"settings",{{"sleep_enabled",false}}},
            {"position_m",b.at("position")},{"velocity_mps",b.at("velocity")},{"angular_velocity_radps",b.at("omega")}});
        fragments.emplace(key,id);
    }
    J walls=d.value("walls",J::array());
    check(walls.is_array()&&walls.size()<=256,"debris.walls");
    for(auto& wall:walls) {
        fields(wall,{"id","position","half","friction","restitution"});
        std::string id=wall.at("id");
        check(!id.empty()&&!s.at("fragments").contains("wall/"+id),"wall.id");
        bounded(wall.at("position"),"wall.position");
        bounded(wall.at("half"),"wall.half");
        data.push_back({{"entity_id","wall/"+id},{"shape",{{"kind","box"},{"half_m",wall.at("half")}}},
            {"position_m",wall.at("position")},{"friction",wall.value("friction",mu)},
            {"restitution",wall.value("restitution",e)}});
    }
    J w=physics::configure({{"bodies",data},{"gravity_mps2",g}});
    std::map<std::string,physics::Body> all;
    for(auto& b:w.at("bodies")) all.emplace(b.at("body_id").get<std::string>(),physics::parse_body(b));
    using Pair=std::pair<std::string,std::string>;
    std::set<Pair> prior;
    for(auto& c:s.at("contacts")) {
        std::string body=c.at("body_id"),wall="wall/"+c.at("wall_id").get<std::string>();
        check(all.contains(wall)&&!fragments.contains(wall)&&prior.insert(std::minmax(body,wall)).second,"debris.contact");
    }
    // 只有幾何證實的裂面與明確保留的牆支撐可繼承接觸。新碰撞仍使用材料恢復率。
    for(auto a=all.begin();a!=all.end();++a) for(auto b=std::next(a);b!=all.end();++b) {
        bool fa=fragments.contains(a->first),fb=fragments.contains(b->first);
        if(!fa&&!fb) continue;
        auto h=physics::sweep(a->second,b->second,0.,128,true);
        if(!h) continue;
        check(h->depth<=1e-8,"debris.initial_overlap");
        if(!(fa&&fb)&&!prior.erase({a->first,b->first})) continue;
        w["contacts"].push_back({{"pair",{a->first,b->first}},{"normal",h->normal},
            {"point_m",h->point},{"normal_impulse_ns",0.},{"restitution_target_mps",0.}});
    }
    check(prior.empty(),"debris.unconfirmed_contact");
    return w;
}

void validate_debris(J& s) {
    // 配置時依真實碎片檢查支撐與初穿透，尚未斷裂時不啟動積分。
    J trial=s;
    for(auto& b:trial.at("bonds")) b["broken"]=true;
    trial["geometry_version"]=2;
    rebuild(trial);
    start_debris(trial);
    for(auto& shell:s.at("shells")) {
        const auto& pieces=s.at("fragments");
        std::string id=shell.at("id");
        if(pieces.contains(id)&&pieces.at(id).contains("radius_m")) {
            shell["shape"]="sphere";
            shell["half"]=pieces.at(id).at("half");
            shell["yaw_rad"]=0.;
        }
    }
}

struct Reaction {
    Vec impulse{}, angular{};
    void add(Vec p,Vec j) {impulse+=j; angular+=cross(p,j);}
};

void sync_debris(J& s,Frame& f) {
    auto& w=s.at("debris_world");
    auto& energy=w.at("energy");
    Vec gravity=w.at("gravity_mps2");
    J supports=J::array(),walls=J::array(),shells=J::array();
    std::map<std::string,Reaction> reactions;
    for(auto event:w.at("events")) {
        if(event.contains("normal_impulse_ns")) {
            Vec point=event.at("point_m");
            Vec impulse=event.at("normal").get<Vec>()*event.at("normal_impulse_ns").get<double>()
                         +event.at("tangent_impulse_ns").get<Vec>();
            reactions[event.at("pair")[0].get<std::string>()].add(point,-impulse);
            reactions[event.at("pair")[1].get<std::string>()].add(point,impulse);
        }
        event["event_id"]=s.at("system_id").get<std::string>()+"/debris/"+event.at("event_id").get<std::string>();
        event["entity_id"]=s.at("entity_id");
        event["system_id"]=s.at("system_id");
        f.events.push_back(std::move(event));
    }
    Moment total;
    double potential=0.;
    for(auto& raw:w.at("bodies")) {
        auto item=physics::parse_body(raw);
        const auto& id=item.body_id;
        const auto& r=reactions[id];
        if(!s.at("bodies").contains(id)) {
            walls.push_back({{"wall_id",id.substr(5)},{"impulse_ns",r.impulse},
                             {"angular_impulse_nms",r.angular},{"external_work_j",0.}});
            continue;
        }
        auto& piece=s.at("fragments").at(item.entity_id);
        auto& group=s.at("bodies").at(id);
        if(!item.dynamic()) {
            Vec weight=gravity*(f.dt*item.mass);
            supports.push_back({{"fragment_id",item.entity_id},{"gravity_impulse_ns",weight},
                {"contact_impulse_ns",r.impulse},{"impulse_ns",-weight-r.impulse},
                {"angular_impulse_nms",-cross(item.p,weight)-r.angular},{"external_work_j",0.}});
        }
        piece["position"]=item.p;
        group["position"]=item.p;
        group["velocity"]=item.v;
        group["omega"]=item.w;
        group["yaw_rad"]=item.yaw;
        Matrix inertia{};
        for(int i=0;i<3;++i) {
            Vec axis{}; axis[i]=1.;
            Vec local=rotate(axis,-item.yaw);
            inertia[i]=physics::rotate({item.inertia.x*local.x,item.inertia.y*local.y,item.inertia.z*local.z},item.yaw);
        }
        group["inertia"]=inertia;
        total.add(item.mass,item.p,item.v,item.w,inertia);
        potential-=item.mass*dot(item.p,gravity);
        Vec h=piece.at("half"),extent=h;
        if(item.kind=="box") {
            double c=std::abs(std::cos(item.yaw)),sn=std::abs(std::sin(item.yaw));
            extent={h.x*c+h.y*sn,h.x*sn+h.y*c,h.z};
        }
        auto shell=box(item.entity_id,item.p,extent);
        shell["half"]=h;
        shell["shape"]=item.kind;
        shell["yaw_rad"]=item.yaw;
        shell["body_id"]=id;
        shells.push_back(shell);
    }
    double residual=energy.at("residual_j");
    double scale=energy.at("before").at("translation_j").get<double>()
                +energy.at("before").at("rotation_j").get<double>()
                +std::abs(energy.at("external_work_j").get<double>());
    if(residual>1e-7*(1.+scale))
        throw Error("EXECUTION_FAILED","Unexplained debris energy gain",{{"residual_j",residual}});
    s["debris_ledger"]={{"tick",f.tick},{"gravity_j",potential},{"total_j",total.kinetic+potential},
        {"external_work_j",energy.at("external_work_j")},{"residual_j",residual},
        {"support_reactions",std::move(supports)},{"wall_reactions",std::move(walls)}};
    s["balance"]=total.summary();
    s["shells"]=std::move(shells);
    survey(s);
}

void advance_debris(J& s,const J& inputs,Frame& f) {
    J intents=J::array();
    bool detached=s.at("bodies").size()==s.at("fragments").size();
    for(auto& e:inputs) {
        const auto& p=e.at("payload");
        if(!p.contains("debris_impulses")) continue;
        const auto& impulses=p.at("debris_impulses");
        check(detached&&impulses.is_array()&&impulses.size()<=256,"debris_impulses");
        for(auto& j:impulses) {
            fields(j,{"fragment_id","impulse_ns","point_m"});
            std::string id=j.at("fragment_id");
            check(s.at("fragments").contains(id)&&!anchored(s,id),"debris_impulses.fragment_id");
            bounded(j.at("impulse_ns"),"impulse_ns");
            J intent={{"entity_id",id},{"kind","impulse"},{"impulse_ns",j.at("impulse_ns")}};
            if(j.contains("point_m")) {
                bounded(j.at("point_m"),"point_m");
                const auto& part=s.at("fragments").at(id);
                Vec torque=cross(j.at("point_m").get<Vec>()-part.at("position").get<Vec>(),j.at("impulse_ns"));
                if(!part.contains("radius_m")&&(torque.x!=0||torque.y!=0))
                    throw Error("CAPABILITY_UNAVAILABLE","Box fragments support only yaw impulses");
                intent["point_m"]=j.at("point_m");
            }
            intents.push_back(std::move(intent));
        }
    }
    if(!detached) return;
    if(!s.contains("debris_world")) {
        s["debris_world"]=start_debris(s);
        s.at("debris_world")["tick"]=f.tick-1;
    }
    auto& world=s.at("debris_world");
    std::set<std::string> fixed;
    for(auto& item:world.at("bodies")) {
        if(item.at("mode")=="static"&&s.at("bodies").contains(item.at("body_id").get<std::string>())
           &&!anchored(s,item.at("entity_id"))) {
            item["mode"]="dynamic";
            item["sleeping"]=false;
        }
        if(item.at("mode")=="static") fixed.insert(item.at("body_id").get<std::string>());
    }
    // M9 不會搜尋雙靜態接觸。固定期間兩端幾何不動，保留舊證據直至解除。
    J resting=J::array(),active=J::array();
    for(auto& contact:world.at("contacts")) {
        auto& pair=contact.at("pair");
        bool pinned=fixed.contains(pair[0].get<std::string>())&&fixed.contains(pair[1].get<std::string>());
        (pinned?resting:active).push_back(contact);
    }
    world["contacts"]=std::move(active);
    physics::step(world,intents);
    for(auto& contact:resting) world["contacts"].push_back(contact);
    sync_debris(s,f);
}
#endif
} // namespace

void fracture_init(J& s) {
    s.erase("debris_world");
    s.erase("debris_ledger");
    auto parts=s.value("fragments",J::array({plank("left",-1),plank("right",1)}));
    auto links=s.value("bonds",J::array({J{{"id","joint"},{"a","left"},{"b","right"},{"threshold_j",10.}}}));
    check(parts.is_array()&&parts.size()>=2&&parts.size()<=256,"fragments");
    check(links.is_array()&&links.size()<=1024,"bonds");
    s["fragments"]=J::object();
    s["bonds"]=J::object();
    s["geometry_version"]=1;
    s["work_ledger"]=J::array();
    s["fracture_work_j"]=0.;
    s["tombstones"]=J::array();
    s.erase("bodies");
    s.erase("split");
    if(!s.contains("entity_id")) s["entity_id"]=s.at("system_id");
    s["material"]=s.value("material","wood");
    s["velocity"]=s.value("velocity",Vec{});
    s["omega"]=s.value("omega",Vec{});
    bounded(s["omega"],"omega");
    bounded(s["velocity"],"velocity");
    s["contacts"]=s.value("contacts",J::array());
    s["supports"]=s.value("supports",J::object());
    check(s.at("contacts").is_array()&&s.at("supports").is_object(),"contacts/supports");
    check(!s.at("entity_id").get<std::string>().empty(),"entity_id");
    auto& pieces=s["fragments"];
    Vec sum{};
    double mass=0.;
    for(auto& p:parts) {
        std::string id=p.at("fragment_id");
        check(!id.empty()&&!pieces.contains(id),"fragment_id");
        Vec center=p.at("position");
        bounded(center,"position");
        double m=p.at("mass_kg");
        check(m>0&&m<=1e9,"mass_kg");
        Matrix inertia{};
        Vec h;
        double volume;
        if(p.contains("radius_m")) {
            double r=p.at("radius_m");
            check(r>0&&r<=1e5&&!p.contains("half"),"radius_m");
            h={r,r,r};
            volume=4.*std::numbers::pi*r*r*r/3.;
            for(int i=0;i<3;++i) inertia[i][i]=.4*m*r*r;
        } else {
            h=p.at("half").get<Vec>();
            bounded(h,"half");
            check(h.x>0&&h.y>0&&h.z>0,"half");
            volume=8*h.x*h.y*h.z;
            for(int i=0;i<3;++i) {
                double a=h[(i+1)%3],b=h[(i+2)%3];
                inertia[i][i]=m*(a*a+b*b)/3.;
            }
        }
        for(auto& other:pieces) {
            Vec d=center-other.at("position").get<Vec>(), span=h+other.at("half").get<Vec>();
            check(std::abs(d.x)>=span.x||std::abs(d.y)>=span.y||std::abs(d.z)>=span.z,"overlapping fragments");
        }
        pieces[id]={{"fragment_id",id},{"mass_kg",m},{"position",center},{"half",h},
                    {"volume_m3",volume},{"inertia",inertia}};
        if(s.contains("debris")&&p.contains("radius_m")) pieces[id]["radius_m"]=h.x;
        mass+=m;
        sum+=m*center;
    }
    check(std::abs(mass-s.value("mass_kg",mass))<1e-9*mass,"mass_kg");
    s["center"]=sum/mass;
    std::set<std::pair<std::string,std::string>> pairs;
    for(auto& b:links) {
        std::string id=b.at("id"),a=b.at("a"),z=b.at("b");
        check(!id.empty()&&!pieces.contains(id)&&!s["bonds"].contains(id),"bond.id");
        check(a!=z&&pieces.contains(a)&&pieces.contains(z)&&pairs.insert(std::minmax(a,z)).second,"bond.pair");
        double threshold=b.at("threshold_j"),weight=b.value("weight",1.);
        check(threshold>=0&&threshold<=1e12&&weight>0&&weight<=1e9,"threshold_j/weight");
        if(b.value("stored_j",0.)!=0.)
            throw Error("CAPABILITY_UNAVAILABLE","Preloaded fracture links are unsupported");
        Vec x=pieces.at(a).at("position"),y=pieces.at(z).at("position");
        Vec hx=pieces.at(a).at("half"),hy=pieces.at(z).at("half"),mid{},h{};
        int axis=-1;
        for(int i=0;i<3;++i) {
            double lo=std::max(x[i]-hx[i],y[i]-hy[i]),hi=std::min(x[i]+hx[i],y[i]+hy[i]);
            if(hi<=lo) {
                check(axis<0,"bond.face_pair");
                axis=i;
            }
            mid[i]=(hi+lo)*.5;
            h[i]=std::abs(hi-lo)*.5;
        }
        check(axis>=0,"bond.axis");
        double area=4*h[(axis+1)%3]*h[(axis+2)%3];
        J bridge=nullptr;
        if(h[axis]>0) {
            for(auto& other:pieces) {
                if(other.at("fragment_id")==a||other.at("fragment_id")==z) continue;
                Vec d=mid-other.at("position").get<Vec>(), span=h+other.at("half").get<Vec>();
                check(std::abs(d.x)>=span.x||std::abs(d.y)>=span.y||std::abs(d.z)>=span.z,"overlapping bridge");
            }
            bridge=box(id,mid,h);
        }
        s["bonds"][id]={{"a",a},{"b",z},{"position",mid},{"axis",axis},{"area_m2",area},
                        {"bridge",bridge},{"threshold_j",threshold},{"weight",weight},{"stored_j",0.},
                        {"broken",false},{"damage_j",0.}};
    }
    for(auto& [id,p]:s.at("supports").items()) {
        check(!s.at("bonds").contains(id)&&pieces.contains(p.at("fragment_id").get<std::string>()),"support");
        if(p.value("preload_j",0.)!=0.) throw Error("CAPABILITY_UNAVAILABLE","Preloaded support");
    }
    for(auto& c:s.at("contacts")) check(pieces.contains(c.at("fragment_id").get<std::string>()),"contact");
    if(!s.contains("probes")) {
        s["probes"]=J::array();
        for(double x:{0.,-1.})
            s["probes"].push_back({{"id",x==0.?"gap":"plank"},{"start",Vec{x,-2.,0}},
                                   {"half",Vec{.125,.125,.125}},{"distance",4.}});
    }
    check(s.at("probes").is_array()&&s.at("probes").size()<=64,"probes");
    rebuild(s);
    check(s.at("bodies").size()==1,"disconnected bond graph");
    if(s.contains("debris")) {
#ifdef B3D_HAS_PHYSICS
        validate_debris(s);
#else
        throw Error("CAPABILITY_UNAVAILABLE","Free fragments require the physics module");
#endif
    }
    survey(s);
}

void fracture_step(J& s,const J& inputs,Frame& f) {
    for(auto& input:inputs) {
        const auto& p=input.at("payload");
        if(p.contains("debris_impulses")) check(s.contains("debris")&&input.at("kind")=="load","debris_impulses");
        auto& bonds=s.at("bonds");
        J shares=J::object();
        Names broken;
        double work=0,spent=0;
        Vec point{};
        std::string kind=input.at("kind");
        if(kind=="release") {
            std::string id=p.at("anchor");
            if(s.at("supports").contains(id)) {
                s.at("supports").erase(id);
                s["work_ledger"].push_back({{"tick",f.tick},{"source",input.at("source")},{"sequence",input.at("sequence")},
                                           {"released",id},{"support_impulse",Vec{}},{"external_work_j",0.}});
                continue;
            }
            check(bonds.contains(id)&&bonds.at(id).at("threshold_j")==0.&&!bonds.at(id).at("broken").get<bool>(),"anchor");
            broken.push_back(id);
            point=bonds.at(id).at("position").get<Vec>();
        } else {
            check(kind=="load","kind");
            point=p.at("point").get<Vec>();
            bounded(point,"point");
            work=p.at("work_j");
            check(work>=0&&work<=1e12,"work_j");
            double total=0;
            for(auto& [id,b]:bonds.items()) {
                if(b.at("broken").get<bool>()||b.at("threshold_j")==0.) continue;
                auto d=point-b.at("position").get<Vec>();
                double score=b.at("weight").get<double>()/(1.+dot(d,d));
                shares[id]=score;
                total+=score;
            }
            for(auto& [id,share]:shares.items()) {
                auto& b=bonds.at(id);
                double threshold=b.at("threshold_j"),previous=b.at("damage_j");
                double next=std::min(threshold,previous+work*(share.get<double>()/total));
                share=next-previous;
                spent+=next-previous;
                b["damage_j"]=next;
                if(next>=threshold) broken.push_back(id);
            }
        }
        s["fracture_work_j"]=s["fracture_work_j"].get<double>()+spent;
        s["work_ledger"].push_back({{"tick",f.tick},{"source",input.at("source")},{"sequence",input.at("sequence")},
                                    {"point",point},{"available_j",work},{"allocated_j",shares},{"spent_j",spent},
                                    {"unused_j",std::max(0.,work-spent)},{"ejection_j",0.}});
        if(broken.empty()) continue;
        if(!s.value("neighbors_ready",true))
            throw Error("CAPABILITY_UNAVAILABLE","Fracture boundary unavailable",{{"system_id",s.at("system_id")}});
        J before=s.at("balance"),old=s.at("shells"),previous=s.at("bodies");
        int version=s.at("geometry_version");
        s["geometry_version"]=version+1;
        double cost=0.;
        for(auto& id:broken) {
            auto& b=bonds.at(id);
            b["broken"]=true;
            b["initial_restitution"]=0.;
            cost+=b.at("damage_j").get<double>();
        }
        J after=rebuild(s);
        if(s.contains("debris")&&s.at("bodies").size()!=s.at("fragments").size())
            throw Error("CAPABILITY_UNAVAILABLE","Free flight requires individually released fragments");
        survey(s);
        s["split"]={{"before",before},{"after",after}};
        for(auto key:{"center","linear_momentum","angular_momentum"}) {
            auto residual=norm(before.at(key).get<Vec>()-after.at(key).get<Vec>());
            if(residual>1e-7*(1+norm(before.at(key).get<Vec>())))
                throw Error("EXECUTION_FAILED","Fracture vector imbalance",{{"field",key},{"residual",residual}});
        }
        for(auto key:{"mass_kg","kinetic_j"}) {
            auto residual=std::abs(before.at(key).get<double>()-after.at(key).get<double>());
            if(residual>1e-7*(1+before.at(key).get<double>()))
                throw Error("EXECUTION_FAILED","Fracture scalar imbalance",{{"field",key},{"residual",residual}});
        }
        Names ids,parents;
        for(auto& [id,b]:previous.items()) {
            if(s.at("bodies").contains(id)) continue;
            parents.push_back(id);
            s["tombstones"].push_back({{"body_id",id},{"tick",f.tick},{"geometry_version",version}});
        }
        for(auto& [id,b]:s.at("bodies").items()) if(!previous.contains(id)) ids.push_back(id);
        std::string system=s.at("system_id");
        f.events.push_back({{"kind","fracture.break"},{"tick",f.tick},{"system_id",system},
            {"event_id",system+"/break/"+std::to_string(f.tick)+"/"+std::to_string(version+1)},
            {"entity_id",s.at("entity_id")},{"parent_id",s.at("entity_id")},{"parent_ids",parents},{"child_ids",ids},
            {"old_geometry_version",version},{"geometry_version",version+1},{"old_bounds",bounds(old)},
            {"new_bounds",bounds(s.at("shells"))},{"position",point},{"material",s.at("material")},
            {"fracture_work_j",cost},{"bonds",broken},{"invalidate",{"contact_cache","collision","navigation","shadow","lighting","acceleration","history"}}});
    }
#ifdef B3D_HAS_PHYSICS
    if(s.contains("debris")) advance_debris(s,inputs,f);
#endif
}
} // namespace b3d::effects
