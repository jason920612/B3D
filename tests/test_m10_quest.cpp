#include "play/island.hpp"
#include "play/bot.hpp"
#include <bit>
#include <cstdint>
#include <iostream>
#include <stdexcept>

using namespace b3d;
using namespace b3d::play;

namespace {
void require(bool ok,const char* condition) {
    if(!ok) throw std::runtime_error(condition);
}
J tap(std::string name,J value) {
    return J::array({{{"action",name},{"value",value}}});
}

bool found(const J& s,const char* reason) {
    for(const auto& event:s.at("events")) if(event.value("reason","")==reason) return true;
    return false;
}

void walk_replay(double yaw,std::uint64_t vx,std::uint64_t vy) {
    auto s=create_session(J::object());
    s["yaw_rad"]=yaw;
    tick(s,tap("move",{0.,1.}));
    const auto& velocity=s.at("velocity_mps");
    require(std::bit_cast<std::uint64_t>(velocity.at(0).get<double>())==vx,"replay walk x");
    require(std::bit_cast<std::uint64_t>(velocity.at(1).get<double>())==vy,"replay walk y");
    require(s.at("speed_mps")==4.,"walking speed");
    tick(s,tap("move",{0.,.5}));
    require(s.at("speed_mps")==2.,"analog walking speed");
}

void round_trip() {
    auto s=create_session(J::object());
    J bot=J::object();
    auto scene=island_scene(s);
    require(scene.at("nodes").contains("Beacon_Lamp") && scene.at("nodes").contains("fuse"),"missing source landmark");
    tick(s,tap("interact",true));
    tick(s,tap("ui","decline"));
    require(s.at("stage")=="available" && !s.at("dialogue"),"decline");
    bool occluded=false,blocked=false,occupied=false,unsafe=false,moving=false,cancelled=false,resumed=false;
    for(int i=0;i<36000;i++) {
        auto o=quest_observe(s);
        if(o.at("target")=="car" && !o.at("driving") && !occupied) {
            J taken=s;
            taken["driver"]="p2";
            tick(taken,tap("interact",true));
            occupied=found(taken,"seat_occupied") && !taken.at("driving") && taken.at("driver")=="p2";
        }
        if(s.at("driving") && !unsafe && s.at("speed_mps")==0.) {
            J blocked_exits=s;
            blocked_exits["blocked_exits"]=true;
            tick(blocked_exits,tap("interact",true));
            unsafe=found(blocked_exits,"unsafe_exit") && blocked_exits.at("driving");
        }
        if(s.at("driving") && !moving && s.at("speed_mps")>3.) {
            J speeding=s;
            tick(speeding,tap("interact",true));
            moving=found(speeding,"vehicle_moving") && speeding.at("driving");
        }
        if(cancelled && !resumed && s.at("stage")=="repairing" && s.at("repair_ticks")==60) {
            s=J::parse(s.dump());
            resumed=s.at("reserved") && s.at("fuses")==1;
            J retry=s;
            tick(retry,tap("ui","retry"));
            require(retry.at("stage")=="equipped" && !retry.at("reserved") && retry.at("fuses")==1 &&
                    !retry.at("driving") && retry.at("position_m")==retry.at("checkpoint"),"checkpoint rollback");
        }
        auto actions=bot_actions(bot,o);
        if(bot.value("failed",false) || bot.value("done",false)) break;
        tick(s,actions);
        blocked|=s.at("walk_control").value("blocked_by","")=="barrier";
        occluded|=found(s,"occluded") && s.at("fuses")==0;
        cancelled|=found(s,"cancelled") && o.at("repair_ticks")==118 && s.at("fuses")==1 &&
                   s.at("rewards")==0 && !s.at("reserved");
        if(s.at("stage")=="completed" && o.at("stage")=="repairing") {
            require(s.at("repair_ticks")==120,"duration");
            require(s.at("cooldown_until").get<Tick>()==s.at("tick").get<Tick>()+300,"cooldown");
            J duplicate=J::parse(s.dump());
            tick(duplicate,tap("ability","repair"));
            require(found(duplicate,"already_completed") && duplicate.at("fuses")==0 &&
                    duplicate.at("rewards")==1 && duplicate.at("beacon"),"double commit");
            require(!island_scene(duplicate).at("nodes").contains("fuse"),"fuse respawned");
        }
    }
    std::cout<<quest_observe(s).dump()<<'\n';
    require(bot.value("done",false) && s.at("returned"),"route");
    require(blocked,"barrier did not block walker");
    require(occluded,"pickup through door");
    require(occupied,"occupied seat");
    require(unsafe,"unsafe exit");
    require(moving,"moving exit");
    require(cancelled,"repair cancellation");
    require(resumed,"resume from snapshot");
    J ids=J::array();
    for(const auto& l:s.at("landmarks")) ids.push_back(l.at("id"));
    require(ids==J::array({"accepted","fuse","city","tower_parking","tower_entry","completed","harbor"}),"landmark order");
    require(!create_session(J::object()).at("beacon"),"new session leaked");
}
}

int main() {
    try {
        // 預設門第 2535 步與移門第 2547 步的重播方向。
        walk_replay(-.12893386713828237,0x400fbc00ab10b988ULL,0xbfe075357be5a38dULL);
        walk_replay(-.13578341877079889,0x400fb498f22957daULL,0xbfe153b102cac0f7ULL);
        round_trip();
    }
    catch(const std::exception& e) { std::cerr<<e.what()<<'\n'; return 1; }
}
