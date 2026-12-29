#include "play/npc_intent.hpp"
#include <chrono>
#include <iostream>
using namespace b3d;
using namespace b3d::physics;

#ifdef B3D_M14_COMPARE
namespace b3d::physics {void character_reference(Body&,Bodies&,const J&,V,Tick);}
#else
#define character_reference character
#endif

void require(bool ok,const char* reason) {
    if(!ok) throw std::runtime_error(reason);
}

Body actor(std::string id,V p) {
    return parse_body({{"entity_id",id},{"position_m",p},{"controller","character"},
                       {"shape",{{"offset_m",{0,0,.9}}}}});
}

Body box(std::string id,V center,V half) {
    return parse_body({{"entity_id",id},{"position_m",center},{"shape",{{"half_m",half}}}});
}

void same(const Body& a,const Body& b) {
    require(J(a.p).dump()==J(b.p).dump() && J(a.v).dump()==J(b.v).dump(),"motion changed");
    require(a.sleeping==b.sleeping,"sleeping state changed");
}

void compare_scene(int which) {
    auto floor=box("floor",{0,0,-.5},{20,20,.5});
    if(which==1) {
        floor.mode="kinematic";
        floor.v={.4,.25,.125};
        floor.w.z=.35;
    }
    Bodies scene{floor};
    if(which==2) scene.push_back(box("step",{1.5,0,.08},{.5,1,.08}));
    if(which==3) scene.push_back(box("wall",{1.1,0,1},{.1,3,1}));
    if(which==4) {
        scene.push_back(box("crate",{1.25,0,.4},{.3,.5,.4}));
        scene.back().mode="dynamic";
        scene.back().sleeping=true;
    }
    if(which==5) {
        scene.push_back(actor("opposing",{1.,0,0}));
        scene.back().v={-1.,0,0};
    }
    if(which==6) {
        scene.push_back(actor("crossing",{.04,2.5,0}));
        scene.back().v={0,-240.,0};
    }
    if(which==7) {
        scene.push_back(actor("other",{0,4,0}));
        scene.back().offset={0,-3.3,.9};
        scene.back().w.z=.2;
    }
    play::NpcMotion moving;
    moving.body=actor("walker",which==8?V{0,0,2}:V{});
    Body reference=moving.body;
    auto old=scene;
    bool contact=false,step=false,push=false;
    for(Tick tick=1;tick<=90;++tick) {
        V velocity{1.5,which==3?.25:0,0};
        moving.authorized=tick!=17;
        const auto expires=tick==33?tick:tick+1;
        const bool allowed=moving.authorized && expires>tick;
        V move=allowed?velocity/std::max(4.,norm(velocity)):V{};
        character_reference(reference,old,{{"kind","character"},{"move",{move.x,move.y}}},{0,0,-9.81},tick);
        play::NpcMove batch[]={{moving,velocity,expires}};
        play::apply_npc_moves(batch,scene,tick);
        require(batch[0].applied==allowed,"intent authority");
        same(moving.body,reference);
        for(size_t i=0;i<scene.size();++i) same(scene[i],old[i]);
        J control={{"look",V{}}};
        moving.write(control);
        require(reference.control.dump()==control.dump(),"contact or feedback changed");
        contact|=!moving.blocked_by.empty();
        step|=moving.stepped;
        push|=!moving.pushed_body_id.empty();
        if(which==1) {
            require(moving.grounded && moving.support_id=="floor","lost support");
            require(moving.support_velocity_mps.z==.125,"platform velocity");
        }
        for(auto* bodies:{&scene,&old}) for(auto& b:*bodies) {
            b.p+=b.v*dt;
            b.yaw+=b.w.z*dt;
        }
    }
    if(which==2) require(step,"no step");
    if(which==3||which==5||which==6) require(contact,"no blocking contact");
    if(which==4) require(push,"missing dynamic push");
    if(which==8) require(moving.grounded,"did not land");
}

void compare_legacy() {
    Bodies scene{box("moving",{0,0,-.5},{20,20,.5})};
    scene[0].mode="kinematic";
    scene[0].v={.8,0,0};
    Body original=actor("walker",{}),now=original;
    for(Tick t=1;t<=160;++t) {
        J input={{"look",{.1,-.1}},{"jump",t==5||t==6||t==128},{"source","p1"},{"sequence",1}};
        if(t%5==0) input["root_delta"]={.01,0,0};
        else input["move"]={.2,.1};
        character_reference(original,scene,input,{0,0,-9.81},t);
        character(now,scene,input,{0,0,-9.81},t);
        same(original,now);
        require(original.control.dump()==now.control.dump(),"legacy changed");
        require(now.control.at("jumped")==J(t==5),"jump sequence");
    }
}

// 只量測控制器與意圖交接。每條相同街道有地面和兩側膠囊，不含導航及分級。
void compare_batch() {
    using Clock=std::chrono::steady_clock;
    constexpr size_t count=1000;
    Bodies scene{box("floor",{0,0,-.5},{20,20,.5}),actor("left",{0,2.5,0}),actor("right",{0,-2.5,0})};
    Bodies baseline;
    std::vector<play::NpcMotion> residents(count);
    std::vector<play::NpcMove> commands;
    for(size_t i=0;i<count;++i) {
        auto& npc=residents[i];
        npc.body=actor("npc-"+std::to_string(i),{});
        baseline.push_back(npc.body);
        commands.push_back({npc,{1.,0,0},100});
    }
    const J intent={{"kind","character"},{"move",{.25,0.}}};
    std::vector<double> original,native;
    for(Tick t=1;t<=34;++t) {
        auto measure=[&](bool direct) {
            auto start=Clock::now();
            if(direct) play::apply_npc_moves(commands,scene,t);
            else for(auto& body:baseline) character_reference(body,scene,intent,{0,0,-9.81},t);
            auto duration=std::chrono::duration<double,std::milli>(Clock::now()-start).count();
            if(t>4) (direct?native:original).push_back(duration);
        };
        measure(t%2==0);
        measure(t%2!=0);
        for(size_t i=0;i<count;++i) {
            const auto& n=residents[i];
            const auto& b=baseline[i];
            require(commands[i].applied && n.grounded && n.body.p.x==b.p.x && n.body.p.y==b.p.y &&
                    n.body.p.z==b.p.z && n.applied_delta.x>0,"batch diverged");
        }
    }
    auto summary=[](std::vector<double> values) {
        auto raw=values;
        std::sort(values.begin(),values.end());
        return J{{"p50_ms",values.at(14)},{"p95_ms",values.at(28)},{"samples_ms",raw}};
    };
    std::cout<<J{{"actors",count},{"warm_ticks",4},{"ticks",30},
                 {"character",summary(original)},{"batch",summary(native)}}.dump()<<'\n';
}

int main(int argc,char** argv) try {
    if(argc==2 && std::string_view(argv[1])=="--benchmark") {
        compare_batch();
        return 0;
    }
    for(int i=0;i<9;++i) compare_scene(i);
    compare_legacy();
    std::cout<<"810 motion frames, 160 jump/root frames passed\n";
    return 0;
} catch(const std::exception& e) {
    std::cerr<<e.what()<<"\n";
    return 1;
}
