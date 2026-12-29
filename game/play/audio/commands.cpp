#include "mixer.hpp"
#include "play/module.hpp"
#include "src/platform.hpp"
#include <algorithm>

namespace b3d::audio {
namespace {
J metadata(const Bank& bank) {
    J clips=J::object();
    for(const auto& [id,c]:bank.clips){
        J peak=J::array();
        for(size_t start=0;start<c.samples.size();start+=4800){
            float highest=0;
            for(auto n=start;n<std::min(start+4800,c.samples.size());++n)
                for(auto s:c.samples[n])highest=std::max(highest,std::abs(s));
            peak.push_back(highest);
        }
        clips[id]={{"frames",c.samples.size()},{"waveform",peak},{"stride",4800},
            {"spatial",c.spatial},{"bus",c.bus},{"digest",sha256(wav(c.samples))}};
    }
    return clips;
}
J render(const Path& dir,const J& p,const J& config,bool save) {
    auto begin=p.value<Tick>("start_tick",0),end=p.value<Tick>("end_tick",60);
    require(begin<end&&end<=3600,"end_tick");
    auto block=p.value<size_t>("block_frames",512);
    require(block>=16&&block<=8192,"block_frames");
    auto bank=std::make_shared<Bank>(config);
    Mixer m(bank);
    m.budget=p.value<size_t>("voice_budget",16);
    require(m.budget>0&&m.budget<=128,"voice_budget");
    m.volume=level(p.value("gain_db",0.));
    std::map<Tick,std::vector<J>> events;
    std::map<Tick,J> listeners;
    auto track=p.value("events",J::array()),path=p.value("listeners",J::array());
    require(track.is_array()&&track.size()<=4096&&path.is_array()&&path.size()<=4096,"track");
    for(auto& e:track){
        Tick t=e.at("tick");
        require(t<end,"events.tick");
        events[t].push_back(e);
    }
    for(auto& e:path){
        Tick t=e.at("tick");
        require(t<end&&!listeners.contains(t),"listeners.tick");
        listeners[t]=e;
    }
    Samples output;
    output.reserve((end-begin)*frames);
    Samples tmp(frames);
    J walls=J::object();
    for(Tick t=0;t<end;++t){
        if(listeners.contains(t)){
            const auto& listener=listeners.at(t);
            if(listener.contains("position_m"))m.listener=point(listener.at("position_m"));
            m.yaw=listener.value("yaw_rad",m.yaw);
            walls=listener.value("occlusion",J::object());
        }
        if(events.contains(t))for(const auto& e:events.at(t))m.submit(e);
        m.locate(walls);
        for(size_t i=0;i<frames;i+=block)
            m.mix(std::span(tmp).subspan(i,std::min(block,frames-i)));
        if(t>=begin)output.insert(output.end(),tmp.begin(),tmp.end());
    }
    auto bytes=wav(output);
    auto pcm=std::string_view(bytes).substr(44);
    auto first=pcm.find_first_not_of(char(0));
    auto result=m.inspect();
    result.update({{"frames",output.size()},{"channels",2},{"backend","offline"},
        {"first_nonzero_frame",first==std::string_view::npos?J(nullptr):J(first/4)},
        {"pcm_digest",sha256(pcm)},{"graph_digest",sha256(config.dump())},{"events",track}});
    if(save){
        auto path_out=dir/"render"/(uuid()+".wav");
        atomic_write(path_out,bytes);
        auto name=path_out.u8string();
        result["path"]=std::string(name.begin(),name.end());
    }
    return result;
}
J monitor(const Path& root,const std::string& id,const J& p,bool edit) {
    auto guard=play::session_file(root,id);
    guard+=".lock";
    FileLock lock(guard);
    auto s=play::read_session(root,id);
    Tick now=s.at("tick");
    auto prefs=s.value("audio",J::object());
    if(edit){
        Tick when=p.value("target_tick",now+1);
        require(when>now&&when<=UINT64_MAX/frames,"target_tick");
        if(s.value("stopped",false))throw Error("REVISION_CONFLICT","Stopped audio session");
        for(auto field:{"mute","gain_db","voice_budget"})if(p.contains(field))prefs[field]=p.at(field);
        require(!prefs.contains("mute")||prefs.at("mute").is_boolean(),"mute");
        level(prefs.value("gain_db",0.));
        auto n=prefs.value<size_t>("voice_budget",16);
        require(n&&n<=128,"voice_budget");
        prefs["target_tick"]=when;
        prefs["sample"]=when*frames;
        s["audio"]=prefs;
        play::write_session(root,s);
    }
    return {{"instance_id",id},{"tick",now},{"audio",prefs},
        {"telemetry",prefs.contains("inspect")?"available":"not_sampled"}};
}
J one(const Path& root,const std::string& id,const J& q) {
    auto op=q.at("operation").get<std::string>();
    const auto& p=q.at("parameters");
    if(op=="game.audio.mix"||op=="game.audio.inspect")return monitor(root,id,p,op=="game.audio.mix");
    auto dir=root/"audio"/sha256(id);
    FileLock lock(dir/"write.lock");
    auto revision=file_exists(dir/"head")?read_file(dir/"head"):std::string("builtin");
    auto fetch=[&](const std::string& ref){
        if(ref=="builtin")return source();
        auto file=dir/"sources"/sha256(ref);
        if(!file_exists(file))throw Error("NOT_FOUND","Unknown audio revision");
        auto data=read_file(file);
        if(sha256(data)!=ref)throw Error("REVISION_CONFLICT","Audio content changed");
        return J::parse(data);
    };
    auto ref=p.value("revision",revision);
    J config=fetch(ref);
    J out={{"asset_id",id},{"revision",ref}};
    if(op=="game.audio.read"){
        out["source"]=config;
        out["clips"]=metadata(Bank(config));
        out["providers"]={{"decoder","pcm16.v1"},{"resampler","linear.v1"},{"mixer","stereo.v1"},
            {"spatializer","equal_power.v1"},{"outputs",{"null","external","offline"}},{"rate_hz",rate}};
#ifdef _WIN32
        out["providers"]["outputs"].push_back("waveOut");
#endif
    }else if(op=="game.audio.plan"){
        if(q.value("base_revision",revision)!=revision || ref!=revision)
            throw Error("REVISION_CONFLICT","Audio source changed",{{"revision",revision}});
        require(p.at("changes").is_object(),"changes");
        auto old=config;
        config.merge_patch(p.at("changes"));
        Bank test(config);
        auto plan=J{{"asset_id",id},{"revision",revision},{"source",config}}.dump();
        auto key=sha256(plan);
        atomic_write(dir/"plans"/sha256(key),plan);
        out.update({{"plan_id",key},{"diff",J::diff(old,config)},{"latency_delta_frames",0}});
    }else {
        if(op=="game.audio.apply"||p.contains("plan_id")){
            auto key=p.at("plan_id").get<std::string>();
            auto file=dir/"plans"/sha256(key);
            if(!file_exists(file))throw Error("NOT_FOUND","No audio plan");
            auto text=read_file(file);
            if(sha256(text)!=key)throw Error("REVISION_CONFLICT","Audio plan modified");
            auto plan=J::parse(text);
            if(plan.at("asset_id")!=id||plan.at("revision")!=revision)
                throw Error("REVISION_CONFLICT","Audio plan expired",{{"revision",revision}});
            config=plan.at("source");
            out["plan_id"]=key;
        }
        if(op=="game.audio.apply"){
            Bank test(config);
            auto data=config.dump();
            auto next=sha256(data);
            atomic_write(dir/"sources"/sha256(next),data);
            atomic_write(dir/"head",next);
            out["revision"]=next;
        }else{
            require(op=="game.audio.preview"||op=="game.audio.render","operation");
            out.update(render(dir,p,config,op=="game.audio.render"||p.value("write_wav",false)));
        }
    }
    return out;
}
}
J operation(const Path& root,const J& q){
    if(!q.contains("targets")||q.at("targets").empty())throw Error("EMPTY_TARGET","Specify audio targets");
    J items=J::array();
    std::string code;
    for(const auto& target:q.at("targets")){
        try{items.push_back(one(root,target,q));}
        catch(const Error& e){
            code=e.code;
            items.push_back({{"target",target},{"error",{{"code",e.code},{"message",e.what()},{"details",e.details}}}});
        }catch(const J::exception& e){
            code="INVALID_ARGUMENT";
            items.push_back({{"target",target},{"error",{{"code",code},{"message",e.what()}}}});
        }
    }
    J result={{"items",items}};
    if(!code.empty())throw Error(items.size()==1?code:"PARTIAL","Audio operation failed",result);
    return result;
}
}
