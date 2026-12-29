#include "pose.hpp"
#include "motion.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <map>
#include <set>

namespace b3d::animation {
namespace {
using V = std::array<double,3>;
using Q = std::array<double,4>;
using M = std::array<double,16>;
constexpr Q identity{0,0,0,1};
void require(bool ok, const std::string& field, J details=J::object()){
    if (!ok) throw Error("INVALID_ARGUMENT", "Invalid animation " + field, details);
}
template<size_t N> std::array<double,N> vec(const J& x){
    require(x.is_array() && x.size()==N,"vector");
    auto a=x.get<std::array<double,N>>();
    for(auto i:a) require(std::isfinite(i),"coordinate");
    return a;
}
V plus(V a,V b,double k=1){for(size_t i=0;i<3;++i)a[i]+=k*b[i]; return a;}
double dot(Q a,Q b){double n=0; for(size_t i=0;i<4;++i)n+=a[i]*b[i]; return n;}
Q unit(Q a){
    double n=std::sqrt(dot(a,a)); require(n>1e-12 && std::isfinite(n),"rotation");
    for(auto& v:a)v/=n;
    return a;
}
Q inv(Q q){return {-q[0],-q[1],-q[2],q[3]};}
Q mul(Q a,Q b){
    return unit({a[3]*b[0]+a[0]*b[3]+a[1]*b[2]-a[2]*b[1],
                 a[3]*b[1]+a[1]*b[3]+a[2]*b[0]-a[0]*b[2],
                 a[3]*b[2]+a[2]*b[3]+a[0]*b[1]-a[1]*b[0],
                 a[3]*b[3]-a[0]*b[0]-a[1]*b[1]-a[2]*b[2]});
}
V cross(V a,V b){return {a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]};}
V rot(Q a,V v){
    V r{a[0],a[1],a[2]};
    auto c=cross(r,v);
    return plus(plus(v,c,2*a[3]),cross(r,c),2);
}
Q mix(Q a,Q b,double t){
    double d=dot(a,b);
    if(d<0){for(auto& x:b)x=-x; d=-d;}
    double u=1-t,v=t;
    if(d<.9995){
        const double angle=std::acos(d);
        u=std::sin(u*angle)/std::sin(angle); v=std::sin(v*angle)/std::sin(angle);
    }
    for(size_t i=0;i<4;++i)a[i]=u*a[i]+v*b[i];
    return unit(a);
}
V pos(const J& a){return a.contains("translation")?vec<3>(a.at("translation")):V{};}
Q quat(const J& a){return a.contains("rotation")?unit(vec<4>(a.at("rotation"))):identity;}
J fk(const J& local,const J& parent){
    auto q=quat(parent);
    return {{"translation",plus(pos(parent),rot(q,pos(local)))},{"rotation",mul(q,quat(local))}};
}
M inverse_bind(const J& transform){
    auto q=inv(quat(transform)); V o=rot(q,pos(transform));
    M m{};
    for(size_t i=0;i<3;++i){
        V axis{}; axis[i]=1;
        auto col=rot(q,axis);
        for(size_t r=0;r<3;++r)m[r*4+i]=col[r];
        m[4*i+3]=-o[i];
    }
    m[15]=1;
    return m;
}
void validate_matrix(M m){
    require(m[12]==0 && m[13]==0 && m[14]==0 && m[15]==1,"affine matrix");
    auto det=m[0]*(m[5]*m[10]-m[6]*m[9])-m[1]*(m[4]*m[10]-m[6]*m[8])+m[2]*(m[4]*m[9]-m[5]*m[8]);
    require(std::isfinite(det) && std::abs(det)>1e-12,"singular inverse bind");
}
V transform(M m,V x){
    V y{};
    for(size_t r=0;r<3;++r)y[r]=m[4*r]*x[0]+m[4*r+1]*x[1]+m[4*r+2]*x[2]+m[4*r+3];
    return y;
}
std::pair<Tick,Tick> rate(const J& base){
    auto n=base.is_object()?base.at("num"):base;
    auto d=base.is_object()?base.value("den",J(1)):J(1);
    require(n.is_number_integer() && d.is_number_integer() && n>=1 && n<=1000000 && d>=1 && d<=100000,"timebase");
    return {n.get<Tick>(),d.get<Tick>()};
}
J interpolate(const J& a,const J& b,double t){
    J out=a;
    if(t==0)return out;
    if(a.contains("bones") && b.contains("bones")){
        for(auto& [id,x]:out["bones"].items()){
            if(!b.at("bones").contains(id))continue;
            const auto& y=b.at("bones").at(id);
            if(x.contains("translation") && y.contains("translation"))
                x["translation"]=plus(pos(x),plus(pos(y),pos(x),-1),t);
            if(x.contains("rotation") && y.contains("rotation"))
                x["rotation"]=mix(quat(x),quat(y),t);
        }
    }
    if(a.contains("curves") && b.contains("curves")){
        for(auto& [id,x]:out["curves"].items())
            if(b.at("curves").contains(id))x=std::lerp(x.get<double>(),b.at("curves").at(id).get<double>(),t);
    }
    return out;
}
}

J capture(const J& p) try {
    const J& source=p.at("source_ref");
    auto base=p.value("timebase",source.value("timebase",J(30)));
    auto [n,d]=rate(base);
    auto policy=p.value("gap_policy",J::object());
    auto limit=policy.value("max_gap",2);
    auto mode=policy.value("long_gap","hold");
    require(limit>=0 && (mode=="hold" || mode=="reject"),"gap_policy");
    auto calibration=p.value("calibration_ref",J::object());
    double scale=calibration.value("scale",1.0),offset=calibration.value("offset_s",0.0);
    require(std::isfinite(scale) && scale>0 && std::isfinite(offset),"calibration");
    std::map<Tick,J> ordered;
    size_t duplicates=0;
    J late=J::array();
    const auto& raw=source.at("samples");
    require(raw.is_array() && !raw.empty() && raw.size()<=1000000,"samples");
    for(size_t i=0;i<raw.size();++i){
        auto frame=raw.at(i);
        auto key=frame.value("seq",J(i));
        require(key.is_number_integer() && key>=0,"seq");
        auto seq=key.get<Tick>();
        if(frame.value("late",false)){late.push_back(seq); continue;}
        if(ordered.contains(seq)){++duplicates; continue;}
        frame["seq"]=seq;
        if(!frame.contains("bones"))frame["bones"]=J::object();
        require(frame.at("bones").is_object(),"bones");
        for(auto& bone:frame["bones"]){
            if(bone.contains("translation"))bone["translation"]=plus({},pos(bone),scale);
            if(bone.contains("rotation"))bone["rotation"]=quat(bone);
        }
        ordered.emplace(seq,std::move(frame));
    }
    require(!ordered.empty() && ordered.rbegin()->first-ordered.begin()->first<1000000,"take length");
    J frames=J::array(),gaps=J::array(),layers=J::object();
    bool complete=!source.value("disconnected",false);
    const auto first=ordered.begin()->first;
    for(auto it=ordered.begin();it!=ordered.end();++it){
        if(it!=ordered.begin()){
            auto prev=std::prev(it);
            Tick missing=it->first-prev->first-1;
            if(missing){
                bool fill=missing<=Tick(limit);
                if(!fill && mode=="reject")complete=false;
                gaps.push_back({{"first",prev->first+1},{"count",missing},{"action",fill?"interpolate":mode}});
                for(Tick j=1;j<=missing;++j){
                    J f=fill?interpolate(prev->second,it->second,double(j)/double(missing+1)):prev->second;
                    f.erase("timestamp");
                    f["seq"]=prev->first+j; f["gap"]=fill?"interpolate":mode;
                    frames.push_back(std::move(f));
                }
            }
        }
        frames.push_back(it->second);
    }
    auto overrides=p.value("overrides",source.value("overrides",J::object()));
    require(overrides.is_object(),"overrides");
    double smoothing=p.value("smoothing",0.);
    require(smoothing>=0 && smoothing<=1,"smoothing");
    layers["cleaned"]=frames;
    for(size_t i=0;i<frames.size();++i){
        auto& f=frames[i];
        f["time_s"]=double(i)*double(d)/double(n)+offset;
        if(smoothing>0 && i>0 && !f.contains("gap") && !frames[i-1].contains("gap"))
            f=interpolate(f,frames[i-1],smoothing);
    }
    layers["filtered"]=frames;
    auto labels=p.value("contact_labels",J::object());
    for(size_t i=0;i<frames.size();++i){
        auto id=std::to_string(i+first);
        if(labels.contains(id))frames[i]["contacts"]=labels.at(id);
        if(overrides.contains(id))frames[i].merge_patch(overrides.at(id));
    }
    layers["contacts"]=labels;
    layers["overrides"]=overrides;
    J take={{"samples",frames},{"timebase",base},{"complete",complete},{"calibration",calibration},
            {"space",source.value("space","local")},{"overrides",overrides}};
    return {{"raw_take",source},{"clean_take",take},{"gaps",gaps},{"layers",layers},{"overrides",overrides},
            {"incomplete",!complete},{"publishable",complete},
            {"quality",{{"late",late},{"duplicates",duplicates},{"complete",complete},{"samples",frames.size()}}}};
} catch(const J::exception& e){ throw Error("INVALID_ARGUMENT",e.what()); }

J compile(const J& p) try {
    auto skeleton=p.at("skeleton_ref");
    auto binding=p.value("binding_ref",J::object());
    auto graph=p.value("graph_ref",J::object());
    validate_motion_graph(graph,p.at("clip_refs").size());
    auto mapping=binding.value("map",J::object());
    auto ratio=binding.value("leg_ratio",1.);
    require(ratio>0 && std::isfinite(ratio),"leg_ratio");
    const auto& bones=skeleton.at("bones");
    require(bones.is_array() && !bones.empty() && bones.size()<=2048,"bones");
    std::map<std::string,J> pending;
    J ids=J::array(),order=J::array(),rest=J::object(),matrices=J::object(),warn=J::array();
    std::string root;
    for(const auto& b:bones){
        auto id=b.at("id").get<std::string>();
        require(!id.empty() && !pending.contains(id),"bone id");
        pending.emplace(id,b); ids.push_back(id);
    }
    for(const auto& id:binding.value("required",J::array()))
        require(pending.contains(id.get<std::string>()),"required bone",{{"missing_bone",id}});
    for(const auto& id:binding.value("optional",J::array()))
        if(!pending.contains(id.get<std::string>()))warn.push_back({{"optional_bone",id}});
    while(!pending.empty()){
        auto count=pending.size();
        for(auto it=pending.begin();it!=pending.end();){
            auto b=it->second;
            auto parent=b.contains("parent") && !b.at("parent").is_null()?b.at("parent").get<std::string>():"";
            if(!parent.empty() && !rest.contains(parent)){++it;continue;}
            if(parent.empty()){
                if(root.empty())root=it->first;
            }else if(b.value("solver",false)) require(pos(b)!=V{},"zero length solver");
            b["parent"]=parent;
            b["translation"]=pos(b); b["rotation"]=quat(b);
            const auto& id=it->first;
            rest[id]=fk(b,parent.empty()?J::object():rest.at(parent));
            auto m=b.contains("inverse_bind")?vec<16>(b.at("inverse_bind")):inverse_bind(rest[id]);
            validate_matrix(m); matrices[id]=m;
            order.push_back(b); it=pending.erase(it);
        }
        require(count!=pending.size(),"cyclic or missing parent");
    }
    skeleton["bones"]=order;
    skeleton["inverse_binds"]=matrices;
    root=binding.value("root",root);
    require(rest.contains(root),"root");
    for(const auto& s:skeleton.value("sockets",J::array())){
        require(rest.contains(s.at("bone").get<std::string>()) && s.at("id").is_string(),"socket");
        pos(s);
    }
    if(skeleton.contains("indices")){
        const auto& indices=skeleton.at("indices");
        require(skeleton.contains("vertices") && skeleton.at("vertices").is_array() &&
                indices.is_array() && !indices.empty() && indices.size()%3==0,"triangle indices");
        const auto count=skeleton.at("vertices").size();
        for(const auto& index:indices)
            require(index.is_number_integer() && index>=0 && index<count,"triangle index");
    }
    if(skeleton.contains("vertices")){
        for(auto& v:skeleton["vertices"]){
            vec<3>(v.at("position"));
            if(v.contains("normal")){
                auto n=vec<3>(v.at("normal"));
                require(std::hypot(n[0],n[1],n[2])>1e-8,"vertex normal");
            }
            if(v.contains("color"))
                for(auto c:vec<3>(v.at("color"))) require(c>=0 && c<=1,"vertex color");
            auto& joints=v.at("joints");
            auto& weights=v.at("weights");
            require(joints.is_array() && weights.is_array() && joints.size()==weights.size(),"weights");
            double sum=0;
            for(size_t k=0;k<joints.size();++k){
                if(joints[k].is_number_integer())joints[k]=ids.at(joints[k].get<size_t>());
                require(rest.contains(joints[k].get<std::string>()),"joint");
                auto w=weights[k].get<double>();
                require(w>=0 && w<=1,"weight"); sum+=w;
            }
            require(std::abs(sum-1)<1e-5,"weight sum");
            if(v.contains("morphs"))for(auto& delta:v["morphs"])vec<3>(delta);
        }
    }
    auto clips=p.at("clip_refs");
    require(clips.is_array() && !clips.empty(),"clip_refs");
    for(auto& c:clips){
        if(c.contains("clean_take"))c=J(c.at("clean_take"));
        require(c.value("complete",true),"incomplete take");
        require(c.value("space","local")=="local","source space");
        auto [n,d]=rate(c.value("timebase",J(30)));
        auto& frames=c.at("samples");
        require(frames.is_array() && !frames.empty() && frames.size()<=1000000,"samples");
        auto interp=c.value("interpolation","LINEAR");
        require(interp=="LINEAR" || interp=="STEP","interpolation");
        c["duration_ticks"]=std::max<Tick>(1,((frames.size()-1)*60*d+n-1)/n);
        auto refs=binding.value("source_rest",J::object());
        auto axes=binding.value("axes",J::object());
        for(auto& f:frames){
            J local=J::object();
            auto channels=f.value("bones",J::object());
            for(const auto& bone:order){
                auto id=bone.at("id").get<std::string>();
                auto source=mapping.value(id,id);
                auto track=channels.value(source,J::object());
                auto ref=refs.value(source,J::object());
                auto axis=axes.contains(id)?unit(vec<4>(axes.at(id))):identity;
                Q q=quat(bone);
                V v=pos(bone);
                if(track.contains("rotation")){
                    auto delta=mul(inv(quat(ref)),quat(track));
                    q=mul(q,mul(mul(axis,delta),inv(axis)));
                }
                if((id==root || binding.value("local_translation",false)) && track.contains("translation"))
                    v=plus(v,rot(axis,plus(pos(track),pos(ref),-1)),id==root?ratio:1.);
                local[id]={{"translation",v},{"rotation",q}};
            }
            f["bones"]=local;
            if(f.contains("curves"))for(const auto& x:f.at("curves"))
                require(x.is_number() && std::isfinite(x.get<double>()),"curve");
        }
    }
    auto face=p.value("face_ref",J::object());
    auto duration=clips.front().at("duration_ticks");
    J out={{"skeleton",skeleton},{"bone_ids",ids},{"clips",clips},{"root",root},{"face",face},
           {"graph",graph},{"warnings",warn},{"duration_ticks",duration},
           {"compression",{{"format","raw"},{"position_error_m",0.0},{"angular_error_rad",0.0}}}};
    sample(out,0,J::object());
    return out;
} catch(const J::exception& e){ throw Error("INVALID_ARGUMENT",e.what()); }

void refresh_skin(const J& compiled,J& pose){
    const auto& sk=compiled.at("skeleton");
    const auto& bones=pose.at("bones");
    J sockets=J::object(),vertices=J::array();
    for(const auto& s:sk.value("sockets",J::array())){
        const auto& b=bones.at(s.at("bone").get<std::string>());
        sockets[s.at("id").get<std::string>()]=plus(pos(b),rot(quat(b),pos(s)));
    }
    for(const auto& v:sk.value("vertices",J::array())){
        auto x=vec<3>(v.at("position")); V y{};
        if(v.contains("morphs"))for(const auto& [id,d]:v.at("morphs").items())
            x=plus(x,vec<3>(d),pose.at("curves").value(id,0.));
        for(size_t i=0;i<v.at("joints").size();++i){
            auto id=v.at("joints").at(i).get<std::string>();
            auto z=transform(vec<16>(sk.at("inverse_binds").at(id)),x);
            const auto& b=bones.at(id);
            y=plus(y,plus(pos(b),rot(quat(b),z)),v.at("weights").at(i).get<double>());
        }
        vertices.push_back(y);
    }
    pose["vertices"]=vertices; pose["sockets"]=sockets;
}

J sample(const J& compiled, Tick elapsed, const J& inputs) try {
    const auto& c=compiled.at("clips").at(inputs.value("clip_index",size_t(0)));
    const auto& frames=c.at("samples");
    auto [n,d]=rate(c.value("timebase",J(30)));
    auto root=compiled.at("root").get<std::string>();
    auto length=std::max<Tick>(1,(frames.size()-1)*60*d);
    auto eval=[&](Tick t){
        auto phase=((t%length)*n)%length;
        if(!inputs.value("loop",true) && t>=c.at("duration_ticks").get<Tick>())return frames.back();
        auto k=phase/(60*d);
        if(c.value("interpolation","LINEAR")=="STEP" || frames.size()==1 ||
           frames.at(k).value("gap","")=="hold")return frames.at(k);
        return interpolate(frames.at(k),frames.at(k+1),double(phase%(60*d))/double(60*d));
    };
    auto f=eval(elapsed);
    auto& local=f["bones"];
    V delta{};
    if(elapsed && frames.size()>1){
        auto prev=eval(elapsed-1);
        delta=plus(pos(local.at(root)),pos(prev.at("bones").at(root)),-1);
        if(inputs.value("loop",true)){
            auto crossings=((((elapsed-1)%length)*n)%length+n)/length;
            auto span=plus(pos(frames.back().at("bones").at(root)),pos(frames.front().at("bones").at(root)),-1);
            delta=plus(delta,span,double(crossings));
        }
    }
    J curves=f.value("curves",J::object()),saturated=J::array(),unmapped=J::array(),conflicts=J::array();
    auto channels=compiled.at("face").value("channels",J::object());
    std::map<std::string,int> priorities;
    for(auto& [id,x]:channels.items()){
        auto target=x.value("target",id);
        double lo=x.value("min",0.),hi=x.value("max",1.);
        require(lo<=hi,"curve range");
        auto weight=curves.value(id,x.value("neutral",0.));
        if(weight<lo || weight>hi)saturated.push_back(id);
        auto priority=x.value("priority",0);
        if(priorities.contains(target)){
            conflicts.push_back(target);
            if(priorities.at(target)>=priority)continue;
        }
        priorities[target]=priority;
        curves[target]=std::clamp(weight,lo,hi);
        if(x.contains("bone")){
            auto& b=local.at(x.at("bone").get<std::string>());
            b["rotation"]=mul(quat(b),mix(identity,quat(x),curves.at(target).get<double>()));
        }
    }
    if(!channels.empty() && f.contains("curves"))
        for(const auto& [id,x]:f.at("curves").items())if(!channels.contains(id))unmapped.push_back(id);
    J world=J::object();
    for(const auto& b:compiled.at("skeleton").at("bones")){
        auto id=b.at("id").get<std::string>(), parent=b.at("parent").get<std::string>();
        if(id==root)local[id]["translation"]=pos(b);
        world[id]=fk(local.at(id),parent.empty()?J::object():world.at(parent));
    }
    J pose={{"bones",world},{"curves",curves},{"contacts",f.value("contacts",J::array())},{"root_delta",delta},
            {"saturated",saturated},{"unmapped",unmapped},{"conflicts",conflicts}};
    refresh_skin(compiled,pose);
    return pose;
} catch(const J::exception& e){ throw Error("INVALID_ARGUMENT",e.what()); }
}
