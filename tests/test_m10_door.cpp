#include "play/island.hpp"
#include <cassert>
#include <iostream>
using namespace b3d;
using namespace b3d::play;

int main() {
    auto a=create_session(J::object()),b=a;
    auto asset=island_scene(a);
    auto door=asset.at("nodes").at("tower_door");
    auto root=door;
    root["mesh"]=nullptr;
    root["matrix"]={1,0,0,1,0,1,0,0,0,0,1,0,0,0,0,1};
    door["parent"]="edited";
    asset["nodes"]={{"tower_door",door},{"edited",root}};
    bind_island_asset(b,asset);
    assert(door_center(a,"tower_door").x==605);
    assert(door_center(b,"tower_door").x==606);
    auto closed=island_bodies(b);
    auto find=[](const auto& bodies) {
        return std::find_if(bodies.begin(),bodies.end(),[](const auto& x){return x.entity_id=="tower_door";});
    };
    auto collider=find(closed);
    assert(collider!=closed.end() && collider->p.x==606 && std::abs(collider->half.x-.08)<1e-8);
    J bot_a=J::object(),bot_b=J::object();
    Tick first=0,later=0;
    for(int i=0;i<36000&&!later;++i) {
        if(!first) {
            auto actions=bot_actions(bot_a,observe(a));
            tick(a,actions);
            if(a.at("tower_open")) {
                first=a.at("tick").get<Tick>();
                assert(!b.at("tower_open"));
                auto rejected=b;
                tick(rejected,actions);
                assert(!rejected.at("tower_open"));
                assert(rejected.at("events").back().at("reason")=="no_target");
            }
        }
        auto actions=bot_actions(bot_b,observe(b));
        tick(b,actions);
        if(b.at("tower_open")) later=b.at("tick").get<Tick>();
    }
    assert(later>first && first>0);
    auto open=island_bodies(b);
    assert(find(open)==open.end());
    auto scene=island_scene(b);
    merge_island_asset(scene,b,asset);
    assert(!scene.at("nodes").at("tower_door").at("visible"));
    std::cout<<J{{"original_tick",first},{"moved_tick",later}}.dump()<<'\n';
}
