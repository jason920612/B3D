#include "mixer.hpp"
#include <algorithm>
#include <numbers>
#include <tuple>

namespace b3d::audio {
std::pair<size_t,size_t> Mixer::bounds(const std::string& cue)const {
    if(auto it=loops.find(cue);it!=loops.end())return it->second;
    const auto& c=bank->clips.at(cue);
    return {c.begin,c.end};
}
bool prefer_snapshot(const J& candidate,const J& existing) {
    if(candidate.at("id")==existing.at("id")&&candidate!=existing)
        throw Error("IDEMPOTENCY_CONFLICT","Conflicting snapshot at the same tick",{{"id",candidate.at("id")}});
    auto a=candidate.value("priority",0),b=existing.value("priority",0);
    return a==b?candidate.at("id")<existing.at("id"):a>b;
}
void Mixer::snapshot(const J& config) {
    require(config.is_object()&&config.contains("id")&&config.at("id").is_string()
        &&config.at("id").get_ref<const std::string&>().size()<=128&&config.at("id")!="","snapshot.id");
    for(const auto& [key,value]:config.items())
        require(key=="id"||key=="priority"||key=="transition_frames"||key=="buses"||key=="loops","snapshot."+key);
    if(config.contains("priority")){
        const auto& p=config.at("priority");
        require(p.is_number_integer()&&p.get<double>()>=-32768&&p.get<double>()<=32767,"snapshot.priority");
    }
    if(config.contains("transition_frames")){
        const auto& n=config.at("transition_frames");
        require(n.is_number_integer()&&n.get<double>()>=0&&n.get<double>()<=rate*10,"snapshot.transition_frames");
    }
    auto routes=bank->routes;
    if(config.contains("buses")){
        const auto& patch=config.at("buses");
        require(patch.is_object(),"snapshot.buses");
        for(const auto& [id,b]:patch.items()){
            auto path="snapshot.buses."+id;
            require(routes.contains(id)&&b.is_object(),path);
            for(const auto& [key,value]:b.items()){
                require((key=="to"&&value.is_string())||(key=="gain_db"&&value.is_number())||
                        ((key=="mute"||key=="solo")&&value.is_boolean()),path+"."+key);
            }
            routes[id].update(b);
        }
    }
    auto next=compile_routes(routes);
    for(auto& b:next){
        const auto& prev=*std::find_if(buses.begin(),buses.end(),[&](const Bus& old){return old.id==b.id;});
        b.peak=prev.peak;
        if(b.target!=prev.gain){
            b.remaining=config.value("transition_frames",0);
            if(b.remaining)b.gain=prev.gain;
        }
    }
    decltype(loops) ranges;
    if(config.contains("loops")){
        const auto& patch=config.at("loops");
        require(patch.is_object(),"snapshot.loops");
        for(const auto& [id,span]:patch.items()){
            auto path="snapshot.loops."+id;
            require(bank->clips.contains(id)&&bank->clips.at(id).loop&&span.is_object()
                    &&span.size()==2&&span.contains("begin")&&span.contains("end"),path);
            const auto& c=bank->clips.at(id);
            auto& a=span.at("begin");
            auto& z=span.at("end");
            require(a.is_number_integer()&&z.is_number_integer()&&a.get<size_t>()>=c.begin
                    &&a.get<size_t>()<z.get<size_t>()&&z.get<size_t>()<=c.end,path);
            ranges[id]={a.get<size_t>(),z.get<size_t>()};
        }
    }
    // Commit only after checking the entire new graph and every source range.
    buses=std::move(next);
    loops=std::move(ranges);
    snapshot_config=config;
    snapshot_sample=sample;
    for(auto& [key,v]:voices)if(bank->clips.at(v.cue).loop){
        auto [begin,end]=bounds(v.cue);
        v.cursor=begin+v.elapsed%(end-begin);
    }
}
void Mixer::submit(const J& event) {
    const auto op=event.value("op","start");
    const std::string key=event.contains("play_key")?event.at("play_key").get<std::string>():
        J::array({event.at("event_id"),event.at("tick"),event.value("target",""),event.at("cue_id"),event.value("ordinal",0)}).dump();
    auto cursor=std::make_pair(key,event.value<Tick>("sequence",0));
    if(auto it=receipts.find(cursor);it!=receipts.end()) {
        if(it->second!=event) throw Error("IDEMPOTENCY_CONFLICT","Audio command collision",{{"play_key",key}});
        return;
    }
    auto next=receipts.upper_bound(cursor);
    if(next!=receipts.end() && next->first.first==key)
        throw Error("REVISION_CONFLICT","Stale audio sequence",{{"play_key",key}});
    if(op=="start") {
        auto cue=event.at("cue_id").get<std::string>();
        require(bank->clips.contains(cue),"cue_id");
        require(!voices.contains(key),"play_key");
        if(voices.size()>=128){++dropped;return;}
        Voice v;
        v.key=key;
        v.cue=cue;
        v.predicted=event.value("predicted",false);
        v.gain=level(event.value("gain_db",0.));
        v.cursor=bounds(cue).first;
        if(event.contains("position_m")) v.location=point(event.at("position_m"));
        voices.emplace(key,v);
    } else {
        require(op=="stop"||op=="update"||op=="confirm"||op=="retract","op");
        if(auto it=voices.find(key);it!=voices.end()) {
            auto& v=it->second;
            if(op=="stop" || (op=="retract"&&v.predicted))v.release=960;
            if(op=="confirm")v.predicted=false;
            if(op=="update") {
                if(event.contains("position_m"))v.location=point(event.at("position_m"));
                if(event.contains("gain_db"))v.gain=level(event.at("gain_db"));
            }
        }
    }
    receipts.emplace(cursor,event);
}
void Mixer::locate(const J& occlusion) {
    std::vector<std::tuple<int,float,std::string>> order;
    for(auto& [key,v]:voices) {
        const auto& c=bank->clips.at(v.cue);
        float gain=c.gain*v.gain;
        double x=0;
        if(c.spatial){
            double dx=v.location[0]-listener[0],dy=v.location[1]-listener[1],dz=v.location[2]-listener[2];
            double d=std::hypot(dx,dy,dz);
            double attenuation=c.reference/std::max(d,c.reference)*std::clamp((c.cutoff-d)/(c.cutoff-c.fade),0.,1.);
            gain*=static_cast<float>(attenuation);
            if(d>0)x=std::clamp((dx*std::sin(yaw)-dy*std::cos(yaw))/d,-1.,1.);
            auto a=(x+1)*std::numbers::pi/4;
            v.pan={gain*static_cast<float>(std::cos(a)),gain*static_cast<float>(std::sin(a))};
            v.query=d>0?occlusion.value(key,"clear"):"clear";
            require(v.query=="clear"||v.query=="blocked"||v.query=="unknown","occlusion");
            auto goal=1.f;
            if(v.query=="unknown"){
                if(++v.unknown<=3)goal=v.goal;
                else ++degraded;
            } else {
                v.unknown=0;
                if(v.query=="blocked")goal=.25f;
            }
            if(goal!=v.goal){v.goal=goal;v.transition=960;}
        }else v.pan={gain,gain};
        if(!v.elapsed && !c.caption.empty()) {
            auto [begin,end]=bounds(v.cue);
            if(captions.size()>=16)captions.erase(captions.begin());
            captions.push_back({{"key",c.caption},{"play_key",key},{"source_m",v.location},
                {"direction",x<-.25?"left":x>.25?"right":"center"},{"sample",sample},{"duration",end-begin}});
        }
        order.emplace_back(c.priority,gain*v.wall,key);
        v.audible=false;
    }
    std::sort(order.begin(),order.end(),[](const auto& a,const auto& b){
        if(std::get<0>(a)!=std::get<0>(b)) return std::get<0>(a)>std::get<0>(b);
        if(std::get<1>(a)!=std::get<1>(b)) return std::get<1>(a)>std::get<1>(b);
        return std::get<2>(a)<std::get<2>(b);
    });
    for(size_t i=0;i<std::min(budget,order.size());++i)voices.at(std::get<2>(order[i])).audible=true;
}
void Mixer::mix(std::span<Stereo> out) {
    std::vector<Samples> tracks(buses.size(),Samples(out.size()));
    auto index=[&](const std::string& id){
        return static_cast<size_t>(std::find_if(buses.begin(),buses.end(),[&](const Bus& b){return b.id==id;})-buses.begin());
    };
    for(auto it=voices.begin();it!=voices.end();) {
        auto& v=it->second;
        const auto& c=bank->clips.at(v.cue);
        auto [begin,end]=bounds(v.cue);
        auto bus=index(c.bus);
        auto& track=tracks.at(bus);
        bool expired=false;
        for(auto& f:track) {
            if(v.transition) {v.wall+=(v.goal-v.wall)/static_cast<float>(v.transition);--v.transition;}
            if(v.audible&&buses[bus].direct) {
                float g=v.wall;
                if(v.release)g*=static_cast<float>(v.release)/960;
                if(c.fade_in)g*=std::min(1.f,static_cast<float>(v.cursor-begin)/static_cast<float>(c.fade_in));
                if(c.fade_out)g*=std::min(1.f,static_cast<float>(end-1-v.cursor)/static_cast<float>(c.fade_out));
                for(int ch=0;ch<2;++ch)f[ch]+=c.samples[v.cursor][ch]*v.pan[ch]*g;
            }
            if(v.release && --v.release==0){expired=true;break;}
            ++v.elapsed;
            if(++v.cursor>=end){
                if(!c.loop){expired=true;break;}
                v.cursor=begin;
            }
        }
        if(expired)it=voices.erase(it);else ++it;
    }
    for(size_t i=0;i<buses.size();++i){
        auto& b=buses[i];
        size_t target=index(b.parent);
        for(size_t n=0;n<out.size();++n){
            if(b.remaining){
                b.gain+=(b.target-b.gain)/static_cast<float>(b.remaining);
                --b.remaining;
            }
            for(int ch=0;ch<2;++ch){
                float value=tracks[i][n][ch]*b.gain;
                b.peak[ch]=std::max(b.peak[ch],std::abs(value));
                if(target<buses.size())tracks[target][n][ch]+=value;
                else out[n][ch]=std::clamp(value*volume,-1.f,1.f);
            }
        }
    }
    sample+=out.size();
}
J Mixer::inspect()const{
    J state={{"sample",sample},{"rate_hz",rate},{"voice_budget",budget},{"captions",captions},
             {"resume_version",1},{"volume",volume},{"snapshot",snapshot_config},{"snapshot_sample",snapshot_sample},
             {"dropped_reason",dropped?J("voice_limit"):J(nullptr)},
             {"dropped",dropped},{"degraded",degraded},{"voices",J::array()}};
    for(auto& [key,v]:voices)
        state["voices"].push_back({{"play_key",key},{"cue_id",v.cue},{"cursor",v.cursor},
            {"elapsed",v.elapsed},{"position_m",v.location},{"gain",v.gain},{"release",v.release},
            {"goal",v.goal},{"transition",v.transition},{"unknown",v.unknown},
            {"pan",v.pan},{"query",v.query},{"occlusion_gain",v.wall},{"virtual",!v.audible},{"predicted",v.predicted}});
    for(auto& b:buses)state["buses"][b.id]={{"gain",b.gain},{"peak",b.peak},{"mute",b.mute},{"to",b.parent},
        {"solo",b.solo},{"direct",b.direct},{"target",b.target},{"remaining",b.remaining}};
    return state;
}
// Only an adjacent island tick can resume. Its event IDs already include the tick,
// so there is no need to serialize the offline mixer's full idempotency ledger.
void Mixer::restore(const J& state) {
    require(state.at("resume_version")==1&&state.at("voices").is_array()&&state.at("voices").size()<=128,
            "audio.resume");
    if(!state.at("snapshot").empty())snapshot(state.at("snapshot"));
    snapshot_sample=state.at("snapshot_sample");
    budget=state.at("voice_budget");
    volume=state.at("volume");
    dropped=state.at("dropped");
    degraded=state.at("degraded");
    captions=state.at("captions");
    require(captions.is_array()&&captions.size()<=16&&budget>0&&budget<=128&&volume>=0&&volume<=16,"audio.monitor");
    for(auto& b:buses){
        const auto& saved=state.at("buses").at(b.id);
        b.peak=saved.at("peak").get<Stereo>();
        b.gain=saved.at("gain");
        b.remaining=saved.at("remaining");
        require(b.gain>=0&&b.gain<=16&&b.remaining>=0&&b.remaining<=rate*10,"audio.bus");
    }
    for(const auto& saved:state.at("voices")){
        Voice v;
        v.cue=saved.at("cue_id").get<std::string>();
        v.key=saved.at("play_key").get<std::string>();
        require(bank->clips.contains(v.cue)&&!voices.contains(v.key),"audio.voice");
        auto [begin,end]=bounds(v.cue);
        v.location=point(saved.at("position_m"));
        v.elapsed=saved.at("elapsed");
        v.cursor=saved.at("cursor");
        require(v.cursor==begin+v.elapsed%(end-begin)&&v.elapsed<=sample,"audio.cursor");
        v.predicted=saved.at("predicted");
        v.gain=saved.at("gain");
        v.wall=saved.at("occlusion_gain");
        v.release=saved.at("release");
        v.goal=saved.at("goal");
        v.transition=saved.at("transition");
        v.unknown=saved.at("unknown");
        require(v.gain>=0&&v.gain<=16&&v.wall>=0&&v.wall<=1&&v.goal>=0&&v.goal<=1
            &&v.release>=0&&v.release<=960&&v.transition>=0&&v.transition<=960
            &&v.unknown>=0&&v.unknown<INT32_MAX,"audio.voice");
        voices.emplace(v.key,v);
    }
}
}
