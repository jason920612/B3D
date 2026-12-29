#include "mixer.hpp"
#include <algorithm>
#include <optional>
#ifdef _WIN32
#include <windows.h>
#include <mmsystem.h>
#pragma comment(lib,"winmm.lib")
#endif

#include "play/island.hpp"
#include "physics/query.hpp"
namespace b3d::audio {
namespace {
#ifdef _WIN32
// No audio callback takes a gameplay lock. WinMM owns each preallocated slot until WHDR_DONE.
class Output {
    HWAVEOUT device=nullptr;
    struct Slot { WAVEHDR header{}; std::array<short,frames*2> data{}; };
    std::array<Slot,8> ring{};
    int attempts=0,fade=0;
    void close() {
        if(!device)return;
        waveOutReset(device);
        for(auto& s:ring)if(s.header.dwFlags&WHDR_PREPARED)waveOutUnprepareHeader(device,&s.header,sizeof(WAVEHDR));
        waveOutClose(device);
        device=nullptr;
    }
public:
    bool enabled;
    Tick overflow=0,queued=0,failed=0;
    MMRESULT error=0;
    explicit Output(bool physical):enabled(physical){}
    ~Output(){close();}
    bool active() const {return device!=nullptr;}
    void play(const Samples& block) {
        if(!enabled)return;
        if(!device) {
            if(attempts++%120)return;
            WAVEFORMATEX format{WAVE_FORMAT_PCM,2,rate,rate*4,4,16,0};
            error=waveOutOpen(&device,WAVE_MAPPER,&format,0,0,CALLBACK_NULL);
            if(error!=MMSYSERR_NOERROR){device=nullptr;++failed;return;}
            fade=960;
            for(auto& slot:ring){
                auto& h=slot.header;
                h={};
                h.lpData=reinterpret_cast<char*>(slot.data.data());
                h.dwBufferLength=sizeof(slot.data);
                if((error=waveOutPrepareHeader(device,&h,sizeof(h)))!=0){++failed;close();return;}
            }
        }
        for(auto& slot:ring){
            auto& h=slot.header;
            if(h.dwFlags&WHDR_INQUEUE)continue;
            size_t i=0;
            for(const auto& frame:block){
                auto scale=32767.f*(1.f-static_cast<float>(fade)/960.f);
                for(auto s:frame)slot.data[i++]=static_cast<short>(std::lround(s*scale));
                if(fade)--fade;
            }
            if((error=waveOutWrite(device,&h,sizeof(h)))!=0){++failed;close();return;}
            queued+=block.size();
            return;
        }
        overflow+=block.size();
    }
};
#else
struct Output {
    bool enabled;
    Tick overflow=0,queued=0,failed=0;
    int error=0;
    explicit Output(bool physical):enabled(physical),failed(physical?1:0),error(physical?-1:0){}
    bool active()const{return false;}
    void play(const Samples&)const{}
};
#endif
bool blocked(const Point& a,const Point& b,const J& session) {
    physics::V from{a[0],a[1],a[2]},to{b[0],b[1],b[2]};
    auto distance=physics::norm(to-from);
    if(distance<.0001)return false;
    auto bodies=play::island_bodies(session,false);
    return physics::raycast(bodies,from,physics::unit(to-from),distance-.0001,"beacon").has_value();
}
std::shared_ptr<const Bank> builtin() {
    static const auto b=std::make_shared<const Bank>(source());
    return b;
}
}
struct Island::Impl {
    Output output;
    Mixer mix{builtin()};
    std::optional<Tick> last;
    Point previous{};
    double stride=0;
    Samples block=Samples(frames);
    std::function<bool(std::span<const float>)> sink;
    std::array<float,frames*2> interleaved{};
    bool external_active=false;
    std::map<std::string,std::string> loops;
    explicit Impl(bool physical):output(physical){}
    void step(const J& s,const J& events) {
        Tick tick=s.at("tick");
        if(s.value("paused",false)||last==tick)return;
        if(last && *last>tick){mix=Mixer(builtin());loops.clear();last.reset();stride=0;}
        mix.sample=tick*frames;
        mix.listener=point(s.at("position_m"));
        mix.listener[2]+=1.55;
        mix.yaw=s.value("yaw_rad",0.);
        if(s.contains("audio") && s.at("audio").is_object()){
            auto& p=s.at("audio");
            if(p.value<Tick>("target_tick",0)<=tick){
                mix.volume=p.value("mute",false)?0:level(p.value("gain_db",0.));
                mix.budget=p.value<size_t>("voice_budget",16);
            }
        }
        auto loop=[&](std::string cue,bool active,Point at) {
            if(active&&!loops.contains(cue)){
                auto key=cue+"-"+std::to_string(tick);
                mix.submit({{"play_key",key},{"cue_id",cue},{"position_m",at}});
                loops.emplace(cue,key);
            }else if(!active&&loops.contains(cue)){
                mix.submit({{"play_key",loops.at(cue)},{"op","stop"},{"sequence",1}});
                loops.erase(cue);
            }
        };
        loop("wind",true,mix.listener);
        loop("rain",s.value("weather","")=="rain",mix.listener);
        loop("engine",s.value("driving",false),mix.listener);
        loop("repair",s.value("stage","")=="repairing",mix.listener);
        loop("beacon",s.value("beacon",false),{607.5,32,10});
        if(last && !s.value("driving",false)&&s.value("grounded",false)){
            stride+=std::hypot(mix.listener[0]-previous[0],mix.listener[1]-previous[1]);
            if(stride>=1.4) {
                stride=0;
                mix.submit({{"event_id","step"},{"tick",tick},{"cue_id","step"},{"position_m",mix.listener}});
            }
        }
        for(auto& event:events){
            auto type=event.value("type","");
            auto target=event.value("target","");
            std::string cue;
            if(type=="interaction.resolved")cue=(target.ends_with("_door") && event.value("result","")=="success")?"door":"click";
            if(type=="ability.resolved"&&event.value("result","")=="success")cue="power";
            if(type=="animation.notify" && event.value("marker","")=="step")cue="step";
            if(type=="contact.begin" && event.value("normal_impulse_ns",0.)>=1)cue="door";
            if(cue.empty())continue;
            J e={{"event_id",event.at("event_id")},{"tick",tick},{"target",target},{"cue_id",cue},
                {"position_m",event.value("position_m",mix.listener)}};
            if(type=="contact.begin")e["gain_db"]=std::clamp(10*std::log10(event.at("normal_impulse_ns").get<double>())-26,-26.,0.);
            mix.submit(e);
        }
        J queries=J::object();
        if(loops.contains("beacon")){
            
            auto key=loops.at("beacon");
            queries[key]=blocked(mix.listener,mix.voices.at(key).location,s)?"blocked":"clear";
        }
        mix.locate(queries);
        mix.mix(block);
        if(sink){
            for(size_t i=0;i<block.size();++i){
                interleaved[2*i]=block[i][0];
                interleaved[2*i+1]=block[i][1];
            }
            try{external_active=sink(interleaved);}
            catch(...){external_active=false;}
            if(external_active)output.queued+=frames;
            else ++output.failed;
        }else output.play(block);
        previous=mix.listener;
        last=tick;
    }
};
Island::Island(bool physical):impl(std::make_unique<Impl>(physical)){}
Island::~Island()=default;
void Island::set_output(std::function<bool(std::span<const float>)> write) {
    require(!impl->last.has_value() && bool(write),"audio.output");
    impl->sink=std::move(write);
    impl->output.enabled=true;
    impl->output.error=0;
    impl->output.failed=0;
}
void Island::step(const J& s,const J& events){impl->step(s,events);}
J Island::inspect()const{
    J state=impl->mix.inspect();
    const auto& device=impl->output;
    state.update({{"backend",impl->external_active?"external":device.active()?"waveOut":"null"},{"requested_device",device.enabled},
        {"device_error",device.error},{"device_failures",device.failed},{"overflow_frames",device.overflow},
        {"queued_frames",device.queued},{"query_tick",impl->last.value_or(0)}});
    return state;
}
}

