#include "mixer.hpp"
#include <algorithm>
#include <cassert>
#include <iostream>
#include <numbers>
using namespace b3d;
using namespace b3d::audio;
namespace {
bool near(double x,double y){return std::abs(x-y)<=.001;}
double power(Stereo v){return v[0]*v[0]+v[1]*v[1];}
J start(const std::string& key,const std::string& cue,Point p={}) {
    return {{"play_key",key},{"cue_id",cue},{"position_m",p}};
}
std::string render(const std::shared_ptr<Bank>& bank,size_t block) {
    Mixer m(bank);
    Samples out(7*frames);
    auto run=[&](size_t a,size_t b){
        for(size_t i=a;i<b;i+=block)m.mix(std::span(out).subspan(i,std::min(b-i,block)));
    };
    run(0,3*frames);
    m.submit(start("pulse","pulse"));
    m.locate(J::object());
    run(3*frames,out.size());
    auto first=std::find_if(out.begin(),out.end(),[](Stereo s){return power(s)>0;});
    assert(first-out.begin()==3*frames && m.sample==7*frames);
    return wav(out);
}
}
int main(){
    auto bank=std::make_shared<Bank>(source());
    auto& test=bank->clips["probe"];
    test.samples.assign(9600,Stereo{.5,.5});
    test.end=test.samples.size();
    test.loop=true;
    Mixer a(bank),b(bank);
    auto command=start("a","probe",{0,1,0});
    a.submit(command);
    a.submit(command);
    b.submit(command);
    b.yaw=std::numbers::pi;
    Samples block(frames);
    auto meter=[&](Mixer& m,const std::string& query="clear"){
        m.locate({{"a",query}});
        m.mix(block);
        return block.back();
    };
    auto left=meter(a),right=meter(b);
    assert(near(left[0],.5)&&near(left[1],0));
    assert(near(right[0],0)&&near(right[1],.5));
    auto& voice=a.voices.at("a");
    voice.location={1,0,0};
    auto center=meter(a);
    assert(near(power(left)/power(center),1)&&near(power(right)/power(center),1));
    voice.location={2,0,0};
    auto far=meter(a);
    assert(near(far[0]/center[0],.5));
    meter(a,"blocked");
    auto wall=meter(a,"blocked");
    assert(near(wall[0]/far[0],.25));
    assert(near(meter(a,"unknown")[0]/far[0],.25));
    assert(voice.query=="unknown");
    meter(a);auto clear=meter(a);
    assert(near(clear[0]/far[0],1));
    auto wave=render(bank,113);
    assert(wave==render(bank,2048));
    auto decoded=decode_pcm(wave);
    assert(!decoded.spatial&&decoded.end==7*frames);
    assert(near(decoded.samples[3*frames][0],.5/std::sqrt(2)));
    auto other=b.inspect();
    a.budget=1;
    a.volume=.25f;
    auto prediction=start("pending","power");
    prediction["predicted"]=true;
    a.submit(prediction);
    auto cursor=voice.cursor;
    meter(a);
    assert(!voice.audible&&voice.cursor==(cursor+frames)%test.end);
    a.submit({{"play_key","pending"},{"op","retract"},{"sequence",1}});
    meter(a);meter(a);meter(a);
    assert(voice.audible&&!a.voices.contains("pending"));
    auto next=start("next","step");
    next["predicted"]=true;
    a.submit(next);
    J confirm={{"play_key","next"},{"op","confirm"},{"sequence",1}};
    a.submit(confirm);a.submit(confirm);
    assert(!a.voices.at("next").predicted && a.voices.size()==2);
    assert(b.inspect()==other);
    bool rejected=false;
    try{a.submit(start("a","step"));}catch(const Error& e){rejected=e.code=="IDEMPOTENCY_CONFLICT";}
    assert(rejected);
    J invalid=source();
    invalid["buses"]["effects"]["to"]="effects";
    rejected=false;
    try{Bank test_bank(invalid);}catch(const Error& e){rejected=e.code=="INVALID_ARGUMENT";}
    assert(rejected);
#ifdef B3D_AUDIO_INTEGRATED
    Island silent(false),external(false);
    size_t calls=0;
    external.set_output([&](std::span<const float> stereo){
        assert(stereo.size()==1600);
        assert(std::any_of(stereo.begin(),stereo.end(),[](float v){return v!=0;}));
        return ++calls!=2;
    });
    J scene={{"position_m",{0,32,0}},{"tick",0}};
    for(int tick=1;tick<=3;++tick){
        scene["tick"]=tick;
        silent.step(scene,J::array());
        external.step(scene,J::array());
        external.step(scene,J::array());
        assert(silent.inspect().at("voices")==external.inspect().at("voices"));
        assert(external.inspect().at("backend")==(tick==2?"null":"external"));
    }
    assert(calls==3 && external.inspect().at("queued_frames")==1600);
    assert(external.inspect().at("device_failures")==1);
#endif
    std::cout<<J{{"AUD-01",{{"left",left},{"center",center},{"right",right},{"distance_ratio",far[0]/center[0]},
        {"occlusion_ratio",wall[0]/far[0]}}},{"AUD-02",{{"first",3*frames},{"length",decoded.end},{"blocks",{113,2048}}}},
        {"AUD-03",{{"virtual_cursor",voice.cursor},{"isolated",b.inspect()==other}}},
        {"device","not_tested"}}.dump()<<'\n';
}
