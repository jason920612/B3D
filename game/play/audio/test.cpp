#include "mixer.hpp"
#include <algorithm>
#include <cassert>
#include <iostream>
#include <numbers>
#ifdef B3D_AUDIO_INTEGRATED
#include "play/trace.hpp"
#endif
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
J simultaneous(){
    auto bank=std::make_shared<Bank>(source());
    auto& probe=bank->clips["probe"];
    probe.loop=true;
    probe.spatial=false;
    probe.bus="world";
    probe.caption="test.probe";
    probe.end=31;
    probe.samples.resize(probe.end);
    probe.samples[12]={.5f,.25f};
    Mixer a(bank),b(bank),reference(bank);
    for(auto* m:{&a,&b,&reference})m->submit(start("loop","probe"));
    auto advance=[&](size_t n){
        Samples changed(n),independent(n),expected(n);
        for(auto* m:{&a,&b,&reference})m->locate(J::object());
        a.mix(changed);b.mix(independent);reference.mix(expected);
        assert(independent==expected&&b.inspect()==reference.inspect());
        return changed;
    };
    advance(5);
    auto before=a.inspect();
    bool rejected=false;
    try{a.snapshot({{"id","bad"},{"buses",{{"effects",{{"to","world"}}},{"world",{{"to","effects"}}}}}});}
    catch(const Error& e){rejected=e.code=="INVALID_ARGUMENT";}
    assert(rejected&&before==a.inspect());
    a.snapshot({{"id","dock"},{"transition_frames",4},
                {"buses",{{"world",{{"to","effects"}}},{"effects",{{"gain_db",-6},{"solo",true}}}}},
                {"loops",{{"probe",{{"begin",3},{"end",14}}}}}});
    assert(a.voices.at("loop").cursor==8);
    a.budget=1;
    auto prediction=start("transient","power");
    prediction["predicted"]=true;
    a.submit(prediction);
    advance(1);
    auto route=a.inspect().at("buses");
    assert(route.at("world").at("to")=="effects"&&route.at("effects").at("remaining")==3);
    assert(near(route.at("effects").at("gain"),1+(level(-6)-1)/4));
    assert(!a.voices.at("loop").audible);
    a.submit({{"play_key","transient"},{"op","retract"},{"sequence",1}});
    advance(960);
    assert(!a.voices.contains("transient"));
    auto cursor=a.voices.at("loop").cursor;
    assert(cursor==12);
    auto resume=advance(1).front();
    assert(near(resume[0],.5*level(-6))&&near(resume[1],.25*level(-6)));
    assert(a.voices.at("loop").audible&&a.captions.size()==2);
    assert(a.captions.at(0).at("key")=="test.probe"&&a.captions.at(0).at("sample")==0);
    a.snapshot({{"id","reset"}});
    assert(a.voices.at("loop").cursor==b.voices.at("loop").cursor);
    auto event=start("accepted","pulse");
    event["predicted"]=true;
    a.budget=2;
    a.submit(event);
    J confirm={{"play_key","accepted"},{"sequence",1},{"op","confirm"}};
    a.submit(confirm);a.submit(confirm);
    auto confirmed=advance(10);
    assert(near(confirmed.front()[0],.5/std::sqrt(2))&&!a.voices.at("accepted").predicted);
    assert(a.captions.size()==3);
    return {{"samples_compared",b.sample},{"independent_cursor",b.voices.at("loop").cursor},
            {"resume_cursor",cursor},{"resume_stereo",resume},{"route",route.at("world").at("to")},
            {"confirmed_captions",a.captions.size()-2}};
}
#ifdef B3D_AUDIO_INTEGRATED
J quest(){
    auto silent=play::create_session(J::object()),mixed=play::create_session(J::object());
    assert(silent.at("instance_id")!=mixed.at("instance_id"));
    silent["audio"]={{"mute",true}};
    mixed["audio"]["pending"]=J::array({
        J{{"target_tick",2},{"voice_budget",1},{"snapshot",{{"id","pier"},{"transition_frames",960},
            {"buses",{{"world",{{"to","effects"},{"gain_db",-3}}}}},
            {"loops",{{"wind",{{"begin",32},{"end",2001}}}}}}}},
        J{{"target_tick",65},{"voice_budget",16},{"snapshot",{{"id","normal"}}}}
    });
    Island null_audio(false),memory(false);
    Tick calls=0,nonzero=0;
    memory.set_output([&](std::span<const float> data){
        ++calls;
        if(calls==20)return false;
        if(calls==21)assert(data[0]==0&&data[1]==0);
        for(float v:data)if(v!=0)++nonzero;
        return true;
    });
    J policy=J::object();
    for(int i=0;i<36000;++i){
        auto actions=play::bot_actions(policy,play::observe(silent));
        assert(!policy.value("failed",false));
        if(policy.value("done",false))break;
        play::tick(silent,actions);
        play::tick(mixed,actions);
        null_audio.step(silent,silent.at("events"));
        memory.step(mixed,mixed.at("events"));
        assert(play::digest(silent)==play::digest(mixed));
        if(calls==20||calls==21||calls==22){
            auto a=null_audio.inspect(),b=memory.inspect();
            assert(a.at("volume")==0&&a.at("backend")=="null"&&a.at("buses").at("world").at("to")=="master");
            assert(b.at("backend")==(calls==20?"null":"external")&&b.at("buses").at("world").at("to")=="effects");
            assert(b.at("recovery_frames")==std::max(0,960-static_cast<int>(calls-20)*frames));
            assert(a.at("sample")==b.at("sample"));
        }
    }
    assert(policy.value("done",false)&&silent.at("returned")==true&&mixed.at("rewards")==1);
    auto state=memory.inspect();
    assert(nonzero&&state.at("device_failures")==1&&state.at("queued_frames")==frames*(calls-1));
    assert(state.at("last_sink_failure").at("reason")=="sink_rejected"&&state.at("last_sink_failure").at("tick")==20);
    return {{"ticks",calls},{"null_digest",play::digest(silent)},{"mixed_digest",play::digest(mixed)},
            {"nonzero_values",nonzero},{"queued_frames",state.at("queued_frames")},{"rewards",mixed.at("rewards")},
            {"returned",mixed.at("returned")},{"simulated_outage_tick",20},{"recovery_frames",960}};
}
#endif
}
int main(int argc,char** argv){
#ifdef B3D_AUDIO_INTEGRATED
    if(argc==2&&std::string_view(argv[1])=="--quest"){
        std::cout<<quest().dump()<<'\n';
        return 0;
    }
#else
    (void)argc;(void)argv;
#endif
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
        {"AUD-03",{{"virtual_cursor",voice.cursor},{"isolated",b.inspect()==other},{"simultaneous",simultaneous()}}},
        {"device","not_tested"}}.dump()<<'\n';
}
