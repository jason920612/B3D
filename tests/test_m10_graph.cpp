#include "play/graph/graph.hpp"
#include "play/graph/script.hpp"
#include <chrono>
#include <iostream>

using namespace b3d;
void check(bool ok) {
    if(!ok) throw std::runtime_error("graph check failed");
}
int main() {
    auto root=std::filesystem::temp_directory_path()/("b3d-graph-"+uuid());
    auto request=[&](std::string op,J p,std::string rev="builtin") {
        J q={{"operation","game.graph."+op},{"base_revision",rev},
             {"targets",{"island.repair"}},{"parameters",p}};
        return graph::operation(root,q).at("items").at(0);
    };
    auto plan=[&](J change,std::string rev="builtin") {
        return request("plan",{{"changes",J::array({change})}},rev);
    };
    auto apply=[&](const J& candidate){ return request("apply",{{"plan_id",candidate.at("plan_id")}}); };
    const auto first=request("read",J::object());
    check(first.at("source")==graph::read_source(root));
    auto moved=plan({{"op","move"},{"node_id","gate"},{"position",{450,180}}});
    check(moved.at("semantic_digest")==first.at("semantic_digest"));
    check(moved.at("layout_digest")!=first.at("layout_digest"));
    auto duration=J{{"op","set"},{"node_id","repair"},{"parameters",{{"duration_ticks",150}}}};
    const auto other=plan(duration);
    auto current=apply(moved);
    check(apply(moved)==current);
    try { apply(other); return 1; }
    catch(const Error& e) { check(e.code=="REVISION_CONFLICT"&&e.details.contains("candidate")); }
    auto revision=current.at("revision").get<std::string>();
    const auto updated=apply(plan(duration,revision));
    check(updated.at("semantic_digest")!=first.at("semantic_digest"));
    auto graph_source=graph::read_source(root);
    check(graph::repair(true,graph_source).at("duration_ticks")==150);
    check(graph::repair(false,graph_source).at("hint")=="need_fuse");
    check(request("read",{{"revision",revision}}).at("source").at("layout").at("gate")==J::array({450,180}));
    revision=updated.at("revision").get<std::string>();
    auto cycle=J::parse(R"({"op":"reconnect","edge_id":"interact",
        "from":{"node_id":"gate","port_id":"yes"},"to":{"node_id":"gate","port_id":"pulse"}})");
    try { plan(cycle,revision); return 2; }
    catch(const Error& e) { check(e.details.at("field")=="instant_cycle"); }
    for(auto ref:{"test.events.lua","test.instructions.lua","test.memory.lua","test.host.lua","untrusted.lua"}) {
        try { plan({{"op","set"},{"node_id","verify"},{"parameters",{{"ref",ref}}}},revision); return 3; }
        catch(const Error& e) {
            check(e.details.contains("candidate"));
            if(std::string(ref)=="untrusted.lua") check(e.code=="PERMISSION_DENIED");
            else check(e.code=="RESOURCE_EXHAUSTED"&&e.details.at("line")==1&&e.details.at("node_id")=="verify");
        }
    }
    check(graph::read_source(root)==graph_source);
    auto start=std::chrono::steady_clock::now();
    for(int i=0;i<1000;++i) check(graph::run_script("repair.lua",i%2==0,42,"verify").at("allowed")==bool(i%2==0));
    auto elapsed=std::chrono::steady_clock::now()-start;
    std::cout << J{{"calls",1000},{"elapsed_us",std::chrono::duration_cast<std::chrono::microseconds>(elapsed).count()},
                   {"semantic_digest",updated.at("semantic_digest")}}.dump() << '\n';
    std::filesystem::remove_all(root);
}
