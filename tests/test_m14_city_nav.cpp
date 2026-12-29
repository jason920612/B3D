#include "npc/city_nav.hpp"
#include "npc/nav.hpp"
#include <iostream>

using namespace b3d;
using physics::V;

static void check(bool ok) {
    if(!ok) throw std::runtime_error("city navigation differed from find_path");
}
int main() try {
    J state,cells=J::array();
    for(std::string side:{"west","east"}) {
        int x=side=="west"?-256:0;
        J floor={{"id",side},{"min_m",{x,-256,0}},{"max_m",{x+256,2560,0}}};
        cells.push_back({{"cell_id",side},{"cell_revision",1},{"collision_digest","flat-"+side},
            {"surfaces",J::array({floor})}});
    }
    J build={{"cell_ids",{"west","east"}},{"profile_ref","walk"},
             {"build_settings",{{"resolution_m",256},{"cells",cells}}}};
    npc::build_tiles(state,build);
    const npc::CityNav graph(state);
    int count=0;
    auto compare=[&](const npc::CityNav& nav,V p,V goal,bool expected) {
        auto from=p.x<0?"west":"east",to=goal.x<0?"west":"east";
        auto ref=npc::find_path(state,{{"profile_digest",state.at("nav").at("profile_digest")},
            {"tick",1},{"start",{{"cell_id",from},{"position_m",p}}},
            {"goal",{{"cell_id",to},{"position_m",goal}}}});
        auto path=nav.search(from,p,to,goal);
        check(nav.complete(from,p,to,goal)==expected && (ref.at("status")=="complete")==expected);
        check(ref.at("cost")==path.cost && ref.at("expanded")==path.expanded && ref.at("regions")==path.regions);
        check(ref.at("corridor").size()==path.corridor.size());
        for(size_t j=0;j<path.corridor.size();++j)
            check(ref.at("corridor").at(j).at("id")==nav.node_id(path.corridor[j]));
        ++count;
    };
    for(int i=0;i<1000;++i) {
        double y=i<100?(i-49.5)*2.5:300.+(i-100)*2.5;
        for(double x:{-100.,0.,50.}) compare(graph,{x,y,0},{190,y,0},true);
    }
    compare(graph,{-100,0,0},{190,2547.5,0},true);
    compare(graph,{190,2547.5,0},{-100,0,0},true);
    // 與投影距離上限恰好相等，下一次則超出上限。
    compare(graph,{-384,128,0},{384,128,0},true);
    auto saved=graph.search("west",{-100,0,0},"east",{190,2547.5,0});
    const auto corridor=saved.corridor;
    try {
        graph.complete("west",{-385,128,0},"east",{384,128,0});
        throw std::runtime_error("accepted invalid projection");
    } catch(const Error& e) {
        check(e.code=="INVALID_ARGUMENT");
    }
    // 同一工作者先縮小圖，再切回兩岸，檢查跨圖殘值與已回傳的走廊。
    const auto original=state;
    auto small=build;
    small["cell_ids"]={"west"};
    small["build_settings"]["cells"]=J::array({cells.at(0)});
    small["build_settings"]["cells"][0]["surfaces"][0]["max_m"]={0,0,0};
    npc::build_tiles(state,small);
    const npc::CityNav single(state);
    compare(single,{-128,-128,0},{-128,-128,0},true);
    compare(single,{-128,-128,0},{190,0,0},false);
    build["blocked_ids"]={"east"};
    npc::build_tiles(state,build);
    compare(npc::CityNav(state),{-100,0,0},{190,0,0},false);
    state=original;
    compare(graph,{-100,0,0},{190,0,0},true);
    check(!corridor.empty() && saved.corridor==corridor);
    std::cout<<count<<" city navigation comparisons passed\n";
} catch(const std::exception& e) {
    std::cerr<<e.what()<<'\n';
    return 1;
}
