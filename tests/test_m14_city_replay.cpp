#include "npc/city.hpp"
#include <fstream>
#include <iostream>
using namespace b3d;

int main(int argc,char** argv) try {
    if(argc!=3) throw std::runtime_error("workers output.jsonl");
    const auto lanes=std::stoul(argv[1]);
    std::ofstream log(argv[2]);
    log.exceptions(std::ios::failbit|std::ios::badbit);
    for(int worlds:{1,4}) {
        std::vector<std::string> ids;
        for(int i=0;i<worlds;++i) ids.push_back("city-"+std::to_string(i));
        npc::CityBatch cities(ids,lanes);
        const auto ticks=worlds==1?61:13;
        for(int t=1;t<=ticks;++t) {
            auto r=cities.step();
            if(r.moves!=1000*worlds) throw std::runtime_error("missing movement");
            J frame={{"worlds",worlds},{"tick",t},{"updated",r.updated},{"starved",r.starved},
                {"deferred",r.deferred},{"max_wait",r.max_wait},{"routes",r.routes},
                {"moves",r.moves},{"quest_events",r.quest_events}};
            for(int i=0;i<worlds;++i) {
                J item=cities.observe(i);
                if(item.at("tick")!=t || item.at("moves")!=t*1000 || item.at("target")!=ids[i])
                    throw std::runtime_error("wrong instance");
                item["lod_sha256"]=sha256(cities.lod_checkpoint(i).dump());
                frame["cities"].push_back(std::move(item));
            }
            log<<frame.dump()<<std::endl;
        }
        for(int i=0;i<worlds;++i) {
            auto before=cities.lod_checkpoint(i);
            try {
                cities.finish_lod(i,{{"quota",1},{"urgent_ids",{"npc-0","npc-1"}}});
                throw std::runtime_error("accepted invalid quota");
            } catch(const Error& e) {
                if(e.code!="RESOURCE_EXHAUSTED" || cities.lod_checkpoint(i)!=before) throw;
            }
            auto report=cities.finish_lod(i,{{"quota",1},{"event_ids",{"npc-0","npc-1"}}});
            log<<J{{"quota",report},{"id",ids[i]},{"lod_sha256",sha256(cities.lod_checkpoint(i).dump())}}.dump()<<std::endl;
        }
    }
    return 0;
} catch(const std::exception& e) {
    std::cerr<<e.what()<<std::endl;
    return 1;
}
