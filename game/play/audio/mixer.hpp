#pragma once
#include "island.hpp"
#include <array>
#include <cmath>
#include <map>
#include <span>
#include <vector>

namespace b3d::audio {
constexpr int rate=48000, frames=rate/60;
using Point=std::array<double,3>;
using Stereo=std::array<float,2>;
using Samples=std::vector<Stereo>;

inline void require(bool valid,const std::string& field) {
    if(!valid) throw Error("INVALID_ARGUMENT","Invalid audio field",{{"field",field}});
}
inline float level(double db){
    require(db>=-120 && db<=24,"gain_db");
    return static_cast<float>(std::pow(10.,db/20));
}
inline Point point(const J& p) {
    require(p.is_array() && p.size()==3,"position_m");
    Point result=p.get<Point>();
    for(auto v:result) require(std::abs(v)<=1e9,"position_m");
    return result;
}
struct Clip {
    Samples samples;
    bool spatial=true,loop=false;
    size_t begin=0,end=0,fade_in=0,fade_out=0;
    int priority=0;
    double reference=1,fade=800,cutoff=1000;
    float gain=1;
    std::string bus="effects",caption;
};
Clip decode_pcm(std::string_view bytes);
std::string wav(std::span<const Stereo> samples);
J source();
struct Bus {
    std::string id,parent;
    float gain=1;
    bool mute=false;
    Stereo signal{},peak{};
    float target=1;
    int remaining=0;
    bool solo=false,direct=true;
};
std::vector<Bus> compile_routes(const J& routes);
struct Bank {
    std::map<std::string,Clip> clips;
    std::vector<Bus> buses;
    J routes;
    explicit Bank(const J& config);
};
struct Voice {
    std::string cue,key;
    Point location{};
    size_t cursor=0;
    Tick elapsed=0;
    Stereo pan{};
    bool audible=false,predicted=false;
    int release=0,transition=0,unknown=0;
    float gain=1,wall=1,goal=1;
    std::string query="clear";
};
struct Mixer {
    std::shared_ptr<const Bank> bank;
    std::map<std::string,Voice> voices;
    std::map<std::pair<std::string,Tick>,J> receipts;
    std::vector<Bus> buses;
    size_t budget=16;
    Tick sample=0,dropped=0,degraded=0;
    Point listener{};
    double yaw=0;
    float volume=1;
    J captions=J::array();
    J snapshot_config=J::object();
    Tick snapshot_sample=0;
    std::map<std::string,std::pair<size_t,size_t>> loops;
    explicit Mixer(std::shared_ptr<const Bank> b):bank(std::move(b)),buses(bank->buses){}
    void submit(const J& event);
    std::pair<size_t,size_t> bounds(const std::string& cue)const;
    void snapshot(const J& config);
    void restore(const J& state);
    void locate(const J& occlusion);
    void mix(std::span<Stereo> out);
    J inspect()const;
};
bool prefer_snapshot(const J& candidate,const J& existing);
}
