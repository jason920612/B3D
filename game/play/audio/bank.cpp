#include "mixer.hpp"
#include <algorithm>
#include <cstring>
#include <numbers>
#include <set>

namespace b3d::audio {
namespace {
unsigned integer(std::string_view data,size_t offset,size_t count=4) {
    require(data.size()>=offset+count,"wav.chunk");
    unsigned value=0;
    for(size_t i=0;i<count;++i) value|=static_cast<unsigned char>(data[offset+i])<<(i*8);
    return value;
}
std::string unhex(const std::string& hex) {
    require(hex.size()%2==0 && hex.size()<=16*1024*1024,"wav_hex");
    std::string out;
    int half=0;
    for(size_t i=0;i<hex.size();++i){
        auto d=std::string_view("0123456789abcdef").find(hex[i]);
        require(d!=std::string_view::npos,"wav_hex");
        half=(half<<4)|static_cast<int>(d);
        if(i%2){out.push_back(static_cast<char>(half));half=0;}
    }
    return out;
}
// 原創非音樂測試脈衝、風雨、腳步、馬達與繼電器音效。固定種子不碰玩法亂數。
Clip synth(const std::string& sound){
    const bool air=sound=="wind"||sound=="rain";
    const bool loop=air||sound=="engine"||sound=="beacon"||sound=="repair";
    require(loop||sound=="pulse"||sound=="door"||sound=="step"||sound=="power"||sound=="click","generator");
    Clip clip;
    clip.loop=loop;
    clip.spatial=!air && sound!="click" && sound!="engine";
    clip.end=loop?rate*2:(sound=="power"?rate:rate/4);
    unsigned seed=1597627;
    double low=0;
    for(size_t i=0;i<clip.end;++i) {
        double t=static_cast<double>(i)/rate;
        seed=seed*1664525u+1013904223u;
        double noise=double(seed>>8)/8388608-1;
        low+=(noise-low)*.09;
        auto wave=[&](double hz){return std::sin(2*std::numbers::pi*t*hz);};
        double value=0;
        if(sound=="wind") value=low*(.12+.05*wave(.5));
        if(sound=="rain") value=(noise-low)*.053+low*.12;
        if(sound=="engine") value=.08*wave(56)+.04*wave(112)+low*.11;
        if(sound=="beacon") value=.2*wave(188)*std::pow(std::max(0.,wave(.5)),5.);
        if(sound=="repair") value=low*.3+.07*wave(99);
        if(sound=="step") value=low*.5*std::exp(-24*t);
        if(sound=="door") value=(low*.5+wave(85)*.3)*std::exp(-20*t);
        if(sound=="click") value=noise*.22*std::exp(-140*t);
        if(sound=="power") value=low*std::exp(-18*t)+.25*wave(120)*std::exp(-4*t);
        if(sound=="pulse") value=i==0?.5:0.;
        auto v=static_cast<float>(value);
        clip.samples.push_back({v,v});
    }
    return clip;
}
}

Clip decode_pcm(std::string_view bytes) {
    require(bytes.size()>=44 && bytes.substr(0,4)=="RIFF" && bytes.substr(8,4)=="WAVE"
        && size_t(integer(bytes,4))+8==bytes.size(),"wav.header");
    unsigned channels=0,hz=0;
    std::string_view data;
    for(size_t offset=12;offset+8<=bytes.size();) {
        auto tag=bytes.substr(offset,4);
        size_t len=integer(bytes,offset+4);
        offset+=8;
        require(offset+len+(len%2)<=bytes.size(),"wav.chunk");
        if(tag=="fmt ") {
            require(len>=16 && !channels && integer(bytes,offset,2)==1 && integer(bytes,offset+14,2)==16,"wav.format");
            channels=integer(bytes,offset+2,2);
            hz=integer(bytes,offset+4);
            require((channels==1||channels==2) && hz>=8000 && hz<=192000
                && integer(bytes,offset+12,2)==2*channels,"wav.layout");
        }
        if(tag=="data")data=bytes.substr(offset,len);
        offset+=len+len%2;
    }
    require(channels && !data.empty() && data.size()%(2*channels)==0,"wav.data");
    size_t count=data.size()/(2*channels);
    Clip clip;
    clip.spatial=channels==1;
    clip.end=count*rate/hz;
    require(clip.end>0 && clip.end<=rate*60,"wav.duration");
    auto read=[&](size_t frame,unsigned channel){
        auto n=integer(data,(frame*channels+channel)*2,2);
        return static_cast<int16_t>(n)/32768.f;
    };
    for(size_t i=0;i<clip.end;++i){
        size_t a=i*hz/rate,b=std::min(count-1,a+1);
        float fraction=static_cast<float>(i*hz%rate)/rate;
        auto at=[&](unsigned c){return std::lerp(read(a,c),read(b,c),fraction);};
        clip.samples.push_back({at(0),at(channels-1)});
    }
    return clip;
}
std::string wav(std::span<const Stereo> samples) {
    std::string data="RIFF";
    auto put=[&](size_t n,int count=4){
        while(count--){data.push_back(static_cast<char>(n&255));n>>=8;}
    };
    put(samples.size()*4+36);
    data+="WAVEfmt ";
    put(16);put(1,2);put(2,2);put(rate);put(rate*4);put(4,2);put(16,2);
    data+="data";put(samples.size()*4);
    for(auto frame:samples)for(auto channel:frame)
        put(static_cast<uint16_t>(std::lround(std::clamp(channel,-1.f,1.f)*32767)),2);
    return data;
}
J source() {
    J config={{"schema_version",1},{"decoder","pcm16.v1"},{"mixer","stereo.v1"},{"output","offline"}};
    for(std::string id:{"world","effects","ui","dialogue","master"})
        config["buses"][id]={{"to",id=="master"?"":"master"},{"gain_db",0}};
    for(std::string id:{"wind","rain","engine","beacon","repair","door","step","power","pulse","click"})
        config["cues"][id]={{"generator",id},{"license","B3D-original"},{"caption","sound."+id},
            {"bus",id=="wind"||id=="rain"?"world":id=="click"?"ui":"effects"},
            {"reference_m",id=="beacon"?90:1},{"priority",id=="power"?20:0}};
    return config;
}
std::vector<Bus> compile_routes(const J& routes) {
    std::vector<Bus> buses;
    require(routes.is_object() && routes.contains("master") && routes.size()<=32,"buses");
    std::set<std::string> sorted;
    while(sorted.size()<routes.size()){
        auto before=sorted.size();
        for(auto& [id,b]:routes.items()){
            if(sorted.contains(id))continue;
            auto to=b.at("to").get<std::string>();
            require(!id.empty() && (id=="master"?to.empty():routes.contains(to)),"buses."+id+".to");
            if(to.empty()||sorted.contains(to)){
                buses.push_back({id,to,level(b.value("gain_db",0.)),b.value("mute",false)});
                buses.back().solo=b.value("solo",false);
                sorted.insert(id);
            }
        }
        require(before<sorted.size(),"buses.cycle");
    }
    std::reverse(buses.begin(),buses.end());
    std::set<std::string> audible;
    for(const auto& b:buses)if(b.solo){
        for(auto id=b.id;!id.empty();id=routes.at(id).at("to").get<std::string>())
            audible.insert(id);
    }
    for(auto& b:buses){
        if(!audible.empty()){
            auto id=b.id;
            while(!id.empty()&&!routes.at(id).value("solo",false))
                id=routes.at(id).at("to").get<std::string>();
            if(id.empty()&&audible.contains(b.id))b.direct=false;
            else if(id.empty())b.mute=true;
        }
        if(b.mute)b.gain=0;
        b.target=b.gain;
    }
    return buses;
}
Bank::Bank(const J& config) {
    require(config.at("schema_version")==1,"schema_version");
    if(config.at("decoder")!="pcm16.v1"||config.at("mixer")!="stereo.v1"||config.at("output")!="offline")
        throw Error("CAPABILITY_UNAVAILABLE","Unsupported audio provider");
    routes=config.at("buses");
    buses=compile_routes(routes);
    const auto& cues=config.at("cues");
    require(cues.is_object() && !cues.empty() && cues.size()<=64,"cues");
    size_t total=0;
    for(auto& [id,c]:cues.items()){
        auto path="cues."+id;
        require(!id.empty() && !c.value("license","").empty(),path+".license");
        require(c.contains("wav_hex")!=c.contains("generator"),path+".clip");
        Clip clip=c.contains("wav_hex")?decode_pcm(unhex(c.at("wav_hex"))):synth(c.at("generator"));
        total+=clip.samples.size();
        require(total<=rate*120,"resident_budget");
        clip.begin=c.value<size_t>("begin",0);
        clip.end=c.value("end",clip.end);
        require(clip.begin<clip.end && clip.end<=clip.samples.size(),path+".range");
        clip.fade_in=c.value<size_t>("fade_in",0);
        clip.fade_out=c.value<size_t>("fade_out",0);
        require(std::max(clip.fade_in,clip.fade_out)<=clip.end-clip.begin,path+".fade");
        clip.loop=c.value("loop",clip.loop);
        clip.gain=level(c.value("gain_db",0.));
        clip.priority=c.value("priority",0);
        clip.reference=c.value("reference_m",1.);
        clip.fade=c.value("fade_m",800.);
        clip.cutoff=c.value("cutoff_m",1000.);
        require(clip.reference>0 && clip.fade>=clip.reference && clip.cutoff>clip.fade,path+".distance");
        clip.caption=c.value("caption",id);
        clip.bus=c.at("bus");
        require(routes.contains(clip.bus),path+".bus");
        clips.emplace(id,std::move(clip));
    }
}
}
