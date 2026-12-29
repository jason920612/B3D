#include "events.hpp"
#include "platform.hpp"
#include "store.hpp"
#include <iostream>
#include <set>

using namespace b3d;
namespace {
void require(bool ok) {
    if (!ok) throw std::runtime_error("Event check failed");
}
template<class F> J reject(const char* code, F f) {
    try { f(); } catch (const Error& e) {
        if (e.code != code) throw;
        return e.details;
    }
    throw std::runtime_error("Expected rejection");
}
void run(const Path& root) {
    std::string id = "run-"+uuid();
    auto state = initial_state({{"fixture","counter"}});
    state.update({{"instance_id",id},{"world_id","coast"},{"generation",1},
                  {"history_limit",3},{"start_tick",0}});
    commit(root,state);
    auto advance_once = [&]() {
        state = b3d::advance(state,J::object());
        commit(root,state);
    };
    advance_once();
    advance_once();
    require(read_events(root,id,0,1).at("cursor")==1);
    require(read_events(root,id,1,5).at("events").size()==1);
    EventOutbox replay(root,id,"bell",2);
    EventOutbox live(root,id,"bell",2,EffectMode::live);
    require(live.collect().at("cursor")==2);
    reject("RESOURCE_EXHAUSTED",[&]{ live.collect(); });
    std::set<std::string> receipts;
    auto receive = [&](const std::string& key,const J&) { return receipts.insert(key).second; };
    reject("PERMISSION_DENIED",[&]{ replay.send_one(receive); });
    require(receipts.empty());
    require(live.send_one(receive));
    require(live.collect().at("pending").size()==1);
    reject("EXECUTION_FAILED",[&]{ live.send_one([&](const std::string& key,const J& event) {
        receive(key,event);
        return false;
    }); });
    EventOutbox restart(root,id,"bell",2,EffectMode::live);
    const auto key = restart.inspect().at("unconfirmed").get<std::string>();
    reject("REVISION_CONFLICT",[&]{ restart.send_one(receive); });
    require(receipts.contains(key));
    restart.reconcile(key,true);
    require(!restart.send_one(receive) && receipts.size()==2);
    advance_once();
    advance_once();
    auto expired = reject("NOT_FOUND",[&]{ read_events(root,id,0,2); });
    require(expired.at("earliest_cursor")==1 && expired.at("snapshot").at("tick")==2);
    require(restart.collect().at("pending").size()==2);
    auto lost = reject("EXECUTION_FAILED",[&]{
        restart.send_one([](const std::string&,const J&){ return false; });
    });
    restart.reconcile(lost.at("key").get<std::string>(),false);
    require(restart.send_one(receive) && receipts.size()==3);
    auto fork = "run-"+uuid();
    state["instance_id"]=fork;
    state["start_tick"]=4;
    state["generation"]=2;
    commit(root,state);
    require(read_events(root,fork,4,1).at("events").empty());
    reject("NOT_FOUND",[&]{ read_events(root,fork,3,1); });
}
}
int main() {
    auto root = std::filesystem::temp_directory_path()/("m6-events-"+uuid());
    if (!std::filesystem::create_directory(root)) return 1;
    run(root);
    std::filesystem::remove_all(root);
    std::cout << "Event cursors, backpressure, deduplication and delivery recovery passed\n";
}
