#include "module.hpp"
#include <set>
#include <algorithm>

namespace b3d::npc {
namespace {
void check(bool ok,const std::string& field) {
    if(!ok) throw Error("INVALID_ARGUMENT","Invalid decision graph",{{"field",field}});
}
bool matches(const std::string& type,const J& v) {
    return type=="bool"?v.is_boolean():type=="int"?v.is_number_integer():
        type=="number"?v.is_number():type=="string"?v.is_string():
        type=="vec3"&&v.is_array()&&v.size()==3&&
        std::all_of(v.begin(),v.end(),[](const J& n){return n.is_number();});
}
}
J compile_graph(const J& p) {
    J graph=p.value("graph",J{{"root","guard"},{"nodes",J::array({
        {{"id","guard"},{"kind","selector"},{"children",{"engage","track","idle"}}},
        {{"id","engage"},{"kind","sequence"},{"children",{"near","attack"}}},
        {{"id","near"},{"kind","condition"},{"field","world.in_range"},{"equals",true}},
        {{"id","attack"},{"kind","action"},{"action","attack"}},
        {{"id","track"},{"kind","action"},{"action","move"}},
        {{"id","idle"},{"kind","action"},{"action","idle"}}})}});
    J fields=p.value("blackboard",J::object());
    check(fields.is_object(),"blackboard");
    fields["world.in_range"]="bool";
    fields["world.visible"]="bool";
    fields["world.heard"]="bool";
    for(auto& [field,t]:fields.items()) {
        check(field.starts_with("world.")||field.starts_with("self.")||field.starts_with("group."),field);
        check(t=="number"||t=="bool"||t=="vec3"||t=="int"||t=="string",field);
    }
    J profile=p.value("profile",J::object());
    for(auto [k,v]:std::initializer_list<std::pair<const char*,int>>{
        {"node_budget",64},{"ray_budget",16},{"expansion_budget",256},{"memory_ticks",60},
        {"switch_margin",250},{"action_ttl",3},{"period",3}}) {
        int n=profile.value(k,v);
        check(n>=(std::string(k)=="ray_budget"||std::string(k)=="switch_margin"?0:1)&&n<=100000,k);
        profile[k]=n;
    }
    J nodes=J::object();
    std::set<std::string> writers;
    check(graph.at("nodes").is_array()&&graph.at("nodes").size()<=1024,"nodes");
    for(auto node:graph.at("nodes")) {
        auto id=node.at("id").get<std::string>(),kind=node.at("kind").get<std::string>();
        check(!id.empty()&&!nodes.contains(id),id);
        auto children=node.value("children",J::array());
        check(children.is_array(),id);
        if(kind=="retry"||kind=="interrupt") check(children.size()==1,id);
        else if(kind=="selector"||kind=="sequence") check(!children.empty(),id);
        else check(children.empty()&&(kind=="condition"||kind=="wait"||kind=="action"),id);
        if(kind=="retry") check(node.value("limit",0)>0&&node.value("limit",0)<=128,id);
        if(kind=="wait") check(node.value("ticks",0)>0,id);
        if(kind=="action") {
            auto act=node.at("action").get<std::string>();
            check(act=="move"||act=="attack"||act=="idle"||act=="interact"||act=="set",id);
            if(act=="set") check(node.contains("set"),id);
        }
        node["reads"]=J::array(); node["writes"]=J::array();
        if(kind=="condition"||kind=="interrupt") {
            auto f=node.at("field").get<std::string>();
            check(fields.contains(f)&&matches(fields.at(f),node.at("equals")),f);
            node["reads"].push_back(f);
        }
        if(node.contains("set")) {
            check(kind=="action"&&node.at("set").is_object(),id);
            for(auto& [f,v]:node.at("set").items()) {
                check(fields.contains(f)&&!f.starts_with("world.")&&matches(fields.at(f),v)&&writers.insert(f).second,f);
                node["writes"].push_back(f);
            }
        }
        node["children"]=children;
        nodes[id]=std::move(node);
    }
    std::set<std::string> seen,visiting;
    std::function<void(std::string)> visit=[&](std::string id) {
        check(nodes.contains(id)&&!visiting.contains(id)&&visiting.size()<128,id);
        if(!seen.insert(id).second) return;
        visiting.insert(id);
        for(const auto& child:nodes.at(id).at("children")) visit(child.get<std::string>());
        visiting.erase(id);
    };
    visit(graph.at("root"));
    J unreachable=J::array();
    for(auto& [id,n]:nodes.items()) if(!seen.contains(id)) unreachable.push_back(id);
    for(auto& id:unreachable) visit(id);
    J plan={{"root",graph.at("root")},{"nodes",nodes},{"fields",fields},{"profile",profile},
        {"unreachable",unreachable},{"version","bt.1"}};
    for(auto k:{"graph_ref","blackboard_ref","profile_ref"}) plan[k]=p.value(k,"builtin");
    plan["graph_digest"]=sha256(plan.dump());
    return plan;
}

void decide(const J& state,J& a,Tick now) {
    const auto& plan=state.at("plan");
    const auto& nodes=plan.at("nodes");
    auto& board=a.at("blackboard");
    auto& stack=a["stack"];
    auto& trace=a["trace"];
    trace=J::array();
    auto test=[&](const J& n) {
        auto k=n.at("field").get<std::string>();
        return board.contains(k)&&board.at(k)==n.at("equals");
    };
    if(!stack.is_array()) stack=J::array();
    for(const auto& frame:stack) {
        const auto& n=nodes.at(frame.at("id").get<std::string>());
        if(n.at("kind")=="interrupt"&&test(n)) {
            stack.clear(); a.erase("intent"); a["cancelled_at"]=now; break;
        }
    }
    auto enter=[&](const J& id){stack.push_back({{"id",id},{"index",0},{"entered",now}});};
    if(stack.empty()) enter(plan.at("root"));
    int budget=plan.at("profile").at("node_budget");
    a["result"]="running";
    while(!stack.empty()&&budget-->0) {
        auto& f=stack.back();
        const auto& n=nodes.at(f.at("id").get<std::string>());
        const auto& children=n.at("children");
        auto kind=n.at("kind").get<std::string>();
        auto i=f.at("index").get<size_t>();
        bool ok=true;
        trace.push_back(n.at("id"));
        if(kind=="condition") ok=test(n);
        else if(kind=="wait") {
            if(now-f.at("entered").get<Tick>()<n.at("ticks").get<Tick>()) return;
        } else if(kind=="action") {
            auto action=n.at("action").get<std::string>();
            if(action=="move") ok=a.contains("goal");
            if(action=="attack"||action=="interact") ok=board.at("world.in_range")==true;
            if(ok) {
                if(n.contains("set")) for(auto& [k,v]:n.at("set").items()) {
                    if(k.starts_with("group.")) a["group_pending"][k]=v;
                    else board[k]=v;
                }
                if(action!="set") a["intent"]={{"action",action},{"tick",now},
                    {"expires",now+plan.at("profile").at("action_ttl").get<Tick>()}};
            }
        } else if(kind=="interrupt"&&test(n)) {
            ok=false; a.erase("intent"); a["cancelled_at"]=now;
        } else {
            bool done=false;
            if(f.contains("last")) {
                ok=f.at("last").get<bool>();
                done=kind=="interrupt"||(kind=="selector"&&ok)||(kind=="sequence"&&!ok)||
                    (kind=="retry"?(ok||i>=n.at("limit").get<size_t>()):i>=children.size());
            }
            if(!done) {
                f["index"]=i+1;
                enter(children.at(kind=="retry"?0:i));
                continue;
            }
        }
        stack.erase(stack.end()-1);
        if(stack.empty()) a["result"]=ok?"success":"failure";
        else stack.back()["last"]=ok;
    }
}
}
