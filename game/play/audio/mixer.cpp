#include "mixer.hpp"
#include <algorithm>
#include <numbers>
#include <tuple>

namespace b3d::audio {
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
        v.cursor=bank->clips.at(cue).begin;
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
        if(v.cursor==c.begin && !c.caption.empty()) {
            if(captions.size()>=16)captions.erase(captions.begin());
            captions.push_back({{"key",c.caption},{"play_key",key},{"source_m",v.location},
                {"direction",x<-.25?"left":x>.25?"right":"center"},{"sample",sample},{"duration",c.end-c.begin}});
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
        auto& track=tracks.at(index(c.bus));
        bool expired=false;
        for(auto& f:track) {
            if(v.transition) {v.wall+=(v.goal-v.wall)/static_cast<float>(v.transition);--v.transition;}
            if(v.audible) {
                float g=v.wall;
                if(v.release)g*=static_cast<float>(v.release)/960;
                if(c.fade_in)g*=std::min(1.f,static_cast<float>(v.cursor-c.begin)/static_cast<float>(c.fade_in));
                if(c.fade_out)g*=std::min(1.f,static_cast<float>(c.end-1-v.cursor)/static_cast<float>(c.fade_out));
                for(int ch=0;ch<2;++ch)f[ch]+=c.samples[v.cursor][ch]*v.pan[ch]*g;
            }
            if(v.release && --v.release==0){expired=true;break;}
            if(++v.cursor>=c.end){
                if(!c.loop){expired=true;break;}
                v.cursor=c.begin;
            }
        }
        if(expired)it=voices.erase(it);else ++it;
    }
    for(size_t i=0;i<buses.size();++i){
        auto& b=buses[i];
        size_t target=index(b.parent);
        for(size_t n=0;n<out.size();++n)for(int ch=0;ch<2;++ch){
            float value=b.mute?0:tracks[i][n][ch]*b.gain;
            b.peak[ch]=std::max(b.peak[ch],std::abs(value));
            if(target<buses.size())tracks[target][n][ch]+=value;
            else out[n][ch]=std::clamp(value*volume,-1.f,1.f);
        }
    }
    sample+=out.size();
}
J Mixer::inspect()const{
    J state={{"sample",sample},{"rate_hz",rate},{"voice_budget",budget},{"captions",captions},
             {"dropped",dropped},{"degraded",degraded},{"voices",J::array()}};
    for(auto& [key,v]:voices)
        state["voices"].push_back({{"play_key",key},{"cue_id",v.cue},{"cursor",v.cursor},
            {"pan",v.pan},{"query",v.query},{"occlusion_gain",v.wall},{"virtual",!v.audible},{"predicted",v.predicted}});
    for(auto& b:buses)state["buses"][b.id]={{"gain",b.gain},{"peak",b.peak},{"mute",b.mute},{"to",b.parent}};
    return state;
}
}
