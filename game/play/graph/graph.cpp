#include "graph.hpp"
#include "script.hpp"
#include "src/platform.hpp"
#include <algorithm>
#include <map>
#include <set>

namespace b3d::graph {
namespace {
using S=std::string;
void require(bool valid,const S& field,const J& id=nullptr) {
    if(!valid) throw Error("INVALID_ARGUMENT","Invalid graph field",{{"field",field},{"id",id}});
}
S name(const J& value) {
    S id=value.get<S>();
    require(!id.empty()&&id.size()<=128&&id.find_first_not_of(
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._/")==S::npos,"id",id);
    return id;
}
const J& types() {
    static const J registry=J::parse(R"({
      "event":{"in":{},"out":{"pulse":"pulse"},"effect":"none"},
      "state":{"in":{},"out":{"value":"count"},"effect":"none"},
      "compare":{"in":{"value":"count"},"out":{"result":"bool"},"effect":"none"},
      "branch":{"in":{"pulse":"pulse","condition":"bool"},"out":{"yes":"pulse","no":"pulse"},"effect":"none"},
      "delay":{"in":{"pulse":"pulse"},"out":{"pulse":"pulse"},"effect":"schedule"},
      "transaction":{"in":{"pulse":"pulse"},"out":{},"effect":"propose"},
      "ui":{"in":{"pulse":"pulse"},"out":{},"effect":"hint"},
      "script":{"in":{"pulse":"pulse"},"out":{"result":"bool"},"effect":"proposal_check"},
      "native":{"in":{"value":"count"},"out":{"value":"count"},"effect":"pure"}
    })");
    return registry;
}
J initial(const S& id) {
    J g={{"graph_id",id},{"schema_version",1},{"nodes",J::array()},{"edges",J::array()},
         {"comments",J::array({"配電盤檢查保險絲，再提出維修請求。"})},{"layout",J::object()},
         {"assets",{{"quest","island.relight@1"},{"ability","repair@1"},{"ui","hud@1"},{"input","player@1"}}}};
    auto node=[&](S n,S type,int x,int y,J p=J::object()){
        g["nodes"].push_back({{"node_id",n},{"type",type},{"type_version",1},{"parameters",p}});
        g["layout"][n]={x,y};
    };
    node("panel","event",40,60,{{"event","panel.interact"}});
    node("inventory","state",40,250,{{"field","fuses"}});
    node("has_fuse","compare",260,250,{{"minimum",1}});
    node("gate","branch",500,170);
    node("repair","transaction",735,70,{{"ability_id","repair"},{"duration_ticks",120}});
    node("missing","ui",735,275,{{"text_key","need_fuse"}});
    node("verify","script",260,60,{{"ref","repair.lua"}});
    auto wire=[&](S id_,S from,S output,S to,S input) {
        g["edges"].push_back({{"edge_id",id_},{"from",{{"node_id",from},{"port_id",output}}},
                            {"to",{{"node_id",to},{"port_id",input}}}});
    };
    wire("interact","panel","pulse","gate","pulse");
    wire("read","inventory","value","has_fuse","value");
    wire("condition","has_fuse","result","gate","condition");
    wire("request","gate","yes","repair","pulse");
    wire("hint","gate","no","missing","pulse");
    wire("mirror","panel","pulse","verify","pulse");
    return g;
}
struct Compiled {
    std::map<S,J> nodes;
    std::map<std::pair<S,S>,std::pair<S,S>> links;
    std::vector<S> order;
    J metadata;
};
Compiled compile(const J& g) {
    require(g.at("schema_version")==1,"schema_version");
    name(g.at("graph_id"));
    require(g.at("nodes").is_array()&&g.at("nodes").size()<=256,"nodes");
    require(g.at("edges").is_array()&&g.at("edges").size()<=1024,"edges");
    require(g.at("layout").is_object()&&g.at("comments").is_array(),"layout");
    require(g.dump().size()<=262144,"graph_size");
    Compiled c;
    J deps=g.value("assets",J::object());
    require(deps.is_object(),"assets");
    const J assets=initial("island.repair").at("assets");
    for(auto& [key,value]:deps.items()) require(assets.contains(key)&&assets.at(key)==value,"asset",key);
    std::set<S> effects;
    for(const auto& node:g.at("nodes")) {
        S n=name(node.at("node_id")), type=name(node.at("type"));
        require(c.nodes.emplace(n,node).second,"duplicate_node",n);
        require(types().contains(type)&&node.at("type_version")==1,"unknown_node",n);
        const auto& p=node.at("parameters");
        require(p.is_object(),"parameters",n);
        auto positive=[&](const S& k) {
            require(p.at(k).is_number_integer()&&p.at(k)>0&&p.at(k)<=36000,k,n);
        };
        if(type=="event") require(p.at("event")=="panel.interact","event",n);
        if(type=="state") require(p.at("field")=="fuses","field",n);
        if(type=="compare") positive("minimum");
        if(type=="delay") positive("ticks");
        if(type=="transaction") {
            positive("duration_ticks");
            require(p.at("ability_id")=="repair","ability_id",n);
            require(effects.insert("repair").second,"write_conflict",n);
        }
        if(type=="ui") {
            name(p.at("text_key"));
            require(effects.insert("hint").second,"write_conflict",n);
        }
        if(type=="script") {
            S ref=name(p.at("ref"));
            deps[ref]=script_digest(ref);
        }
        if(type=="native") {
            if(p.value("permission","")!="counter.write") throw Error("PERMISSION_DENIED","Explicit native permission required");
            const S candidate=name(p.at("candidate"));
            deps[candidate]=module_lock(candidate);
        }
    }
    for(auto& [n,pos]:g.at("layout").items())
        require(c.nodes.contains(n)&&pos.is_array()&&pos.size()==2&&pos[0].is_number()&&pos[1].is_number(),"layout",n);
    std::map<S,J> edges;
    std::map<S,std::vector<S>> next;
    std::map<S,int> indegree;
    for(const auto& e:g.at("edges")) {
        const auto id=name(e.at("edge_id"));
        require(edges.emplace(id,e).second,"duplicate_edge",id);
        auto endpoint=[&](const S& key,const S& dir) {
            const J& ep=e.at(key);
            S n=name(ep.at("node_id")), port=name(ep.at("port_id"));
            require(c.nodes.contains(n),"node_id",id);
            const auto& ports=types().at(c.nodes.at(n).at("type").get<S>()).at(dir);
            require(ports.contains(port),"port_id",id);
            return std::make_pair(n,port);
        };
        auto a=endpoint("from","out"),b=endpoint("to","in");
        auto type=[&](const S& n){return c.nodes.at(n).at("type").get<S>();};
        require(types().at(type(a.first)).at("out").at(a.second)==types().at(type(b.first)).at("in").at(b.second),"port_type",id);
        require(c.links.emplace(b,a).second,"single_input",id);
        if(type(b.first)!="delay") {
            ++indegree[b.first];
            next[a.first].push_back(b.first);
        }
    }
    J map=J::array();
    std::set<S> ready;
    for(auto& [n,node]:c.nodes) {
        for(auto& [port,_]:types().at(node.at("type").get<S>()).at("in").items())
            require(c.links.contains({n,port}),"unconnected_input",n);
        if(!indegree[n]) ready.insert(n);
    }
    while(!ready.empty()) {
        S n=*ready.begin();
        ready.erase(ready.begin());
        J line={{"instruction",c.order.size()},{"node_id",n}};
        const auto& node=c.nodes.at(n);
        if(node.at("type")=="script") {
            line["script"]=node.at("parameters").at("ref");
            line["line"]=1;
        }
        map.push_back(line);
        c.order.push_back(n);
        for(auto& target:next[n]) if(--indegree[target]==0) ready.insert(target);
    }
    require(c.order.size()==c.nodes.size(),"instant_cycle");
    J semantics={{"schema_version",1},{"nodes",c.nodes},{"edges",edges},{"dependencies",deps}};
    c.metadata={{"semantic_digest",sha256(semantics.dump())},{"source_map",map},{"dependencies",deps},
      {"layout_digest",sha256(J::array({g.at("layout"),g.at("comments")}).dump())}};
    return c;
}
J evaluate(const Compiled& c,const J& frame) {
    const Tick tick=frame.value("tick",Tick{0});
    const bool fuse=frame.value("has_fuse",false);
    std::map<std::pair<S,S>,J> output;
    J scripts=J::object(),pending=frame.value("pending",J::object());
    J result={{"allowed",false},{"duration_ticks",120},{"hint",""}};
    for(const auto& n:c.order) {
        const auto& node=c.nodes.at(n);
        const S type=node.at("type");
        auto input=[&](const S& port)->const J& { return output.at(c.links.at({n,port})); };
        auto publish=[&](const S& port,J value){ output[{n,port}]=value; };
        const auto& p=node.at("parameters");
        if(type=="event") publish("pulse",frame.value("interact",true));
        if(type=="state") publish("value",int(fuse));
        if(type=="compare") publish("result",input("value")>=p.at("minimum"));
        if(type=="branch") {
            publish("yes",input("pulse")==true&&input("condition")==true);
            publish("no",input("pulse")==true&&input("condition")==false);
        }
        if(type=="delay") {
            J& queue=pending[n];
            if(queue.is_null()) queue=J::array();
            require(queue.is_array()&&queue.size()<=36000,"pending",n);
            publish("pulse",std::erase_if(queue.get_ref<J::array_t&>(),[&](const J& due){return due<=tick;})>0);
        }
        if(type=="transaction") {
            result["duration_ticks"]=p.at("duration_ticks");
            result["allowed"]=input("pulse")==true&&fuse;
        }
        if(type=="ui"&&input("pulse")==true) result["hint"]=p.at("text_key");
        if(type=="script") {
            if(input("pulse")==true) scripts[n]=run_script(p.at("ref").get<S>(),fuse,frame.value("seed",Tick{0}),n);
            publish("result",scripts.contains(n)&&scripts.at(n).at("allowed")==true);
        }
        if(type=="native") {
            auto& lock=c.metadata.at("dependencies").at(p.at("candidate").get<S>());
            publish("value",module_step(lock,input("value").get<std::int64_t>()));
        }
    }
    for(auto& [n,node]:c.nodes) if(node.at("type")=="delay"&&output.at(c.links.at({n,"pulse"}))==true) {
        auto delta=node.at("parameters").at("ticks").get<Tick>();
        require(tick+delta>tick,"tick_overflow");
        pending[n].push_back(tick+delta);
    }
    result["scripts"]=scripts;
    result["pending"]=pending;
    return result;
}
J apply_changes(J g,const J& changes) {
    require(changes.is_array()&&!changes.empty()&&changes.size()<=1024,"changes");
    for(const auto& change:changes) {
        const S op=name(change.at("op"));
        if(op=="import") { g=change.at("source"); continue; }
        if(op=="comments") {g["comments"]=change.at("value"); continue;}
        const bool edge=op=="connect"||op=="disconnect"||op=="reconnect";
        auto& items=g.at(edge?"edges":"nodes");
        if(op=="add"||op=="connect") {
            items.push_back(change.at(edge?"edge":"node"));
            continue;
        }
        const S key=edge?"edge_id":"node_id";
        const S id=name(change.at(key));
        auto it=std::find_if(items.begin(),items.end(),[&](auto& item){return item.at(key)==id;});
        require(it!=items.end(),key,id);
        if(op=="move") g["layout"][id]=change.at("position");
        else if(op=="set") (*it)["parameters"].update(change.at("parameters"));
        else if(op=="remove") {items.erase(it);g.at("layout").erase(id);}
        else if(op=="disconnect") items.erase(it);
        else if(op=="reconnect") {
            (*it)["from"]=change.at("from");
            (*it)["to"]=change.at("to");
        }
        else require(false,"op",op);
    }
    return g;
}
Path folder(const Path& root,const S& id) {return root/"graphs"/sha256(name(id));}
J load_version(const Path& dir,const S& id,const S& rev) {
    J g;
    if(rev=="builtin"&&id=="island.repair") return initial(id);
    if(rev=="new"&&id!="island.repair") return initial(id);
    auto path=dir/("revision-"+sha256(rev)+".json");
    if(!file_exists(path)) throw Error("NOT_FOUND","Unknown graph revision",{{"revision",rev}});
    g=J::parse(read_file(path));
    require(sha256(g.dump())==rev&&g.at("graph_id")==id,"revision");
    return g;
}
S head(const Path& dir,const S& id) {
    if(file_exists(dir/"head")) return read_file(dir/"head");
    return id=="island.repair"?"builtin":"new";
}
J one(const Path& root,const S& id,const J& q) {
    const auto dir=folder(root,id);
    FileLock lock(dir/"writer.lock");
    const S current=head(dir,id),op=q.at("operation");
    const auto& p=q.at("parameters");
    if(op=="game.graph.read") {
        S rev=p.value("revision",current);
        if(rev=="new") throw Error("NOT_FOUND","Graph does not exist");
        auto g=load_version(dir,id,rev);
        auto compiled=compile(g);
        J item=compiled.metadata;
        item.update(J{{"revision",rev},{"source",g},{"types",types()},
                      {"port_contract",{{"in","one"},{"out","many"},{"pulse","event"},{"count","item"},{"bool","unitless"}}}});
        if(p.contains("preview")) item["preview"]=evaluate(compiled,p.at("preview"));
        return item;
    }
    if(op=="game.graph.plan") {
        const S base=q.at("base_revision");
        auto before=load_version(dir,id,base);
        auto candidate=apply_changes(before,p.at("changes"));
        if(base!=current) throw Error("REVISION_CONFLICT","Graph changed",{{"current",load_version(dir,id,current)},{"candidate",candidate}});
        require(candidate.at("graph_id")==id,"graph_id");
        try {
            auto compiled=compile(candidate);
            J item=compiled.metadata;
            J trial=J::array();
            for(bool has:{false,true}) {
                auto result=evaluate(compiled,J{{"has_fuse",has}});
                if(id=="island.repair") require(result.at("allowed")==has,"repair_invariant");
                trial.push_back(result);
            }
            J plan={{"base_revision",base},{"source",candidate},{"semantic_digest",item.at("semantic_digest")}};
            S key=sha256(plan.dump());
            atomic_write(dir/("plan-"+key+".json"),plan.dump());
            item.update(J{{"plan_id",key},{"diff",J::diff(before,candidate)},{"checks",trial},{"base_revision",base}});
            return item;
        } catch(Error& error) {error.details["candidate"]=candidate; throw;}
    }
    require(op=="game.graph.apply","operation");
    S key=name(p.at("plan_id"));
    require(key.size()==64&&key.find_first_not_of("0123456789abcdef")==S::npos,"plan_id");
    auto path=dir/("plan-"+key+".json");
    if(!file_exists(path)) throw Error("NOT_FOUND","Graph plan not found");
    auto plan=J::parse(read_file(path));
    require(sha256(plan.dump())==key,"plan_integrity");
    const auto& candidate=plan.at("source");
    require(candidate.at("graph_id")==id,"graph_id");
    S revision=sha256(candidate.dump());
    if(plan.at("base_revision")!=current&&revision!=current)
        throw Error("REVISION_CONFLICT","Graph changed",{{"current",load_version(dir,id,current)},{"candidate",candidate}});
    auto item=compile(candidate).metadata;
    if(item.at("semantic_digest")!=plan.at("semantic_digest")) throw Error("PLAN_EXPIRED","Dependency changed");
    atomic_write(dir/("revision-"+sha256(revision)+".json"),candidate.dump());
    atomic_write(dir/"head",revision);
    item["revision"]=revision;
    return item;
}
}
J read_source(const Path& root,const S& id) {
    auto dir=folder(root,id);
    auto rev=head(dir,id);
    if(rev=="new") throw Error("NOT_FOUND","Graph does not exist");
    return load_version(dir,id,rev);
}
J repair(bool has_fuse,const J& source) {
    auto result=evaluate(compile(source.empty()?initial("island.repair"):source),{{"has_fuse",has_fuse}});
    if(result.at("scripts").contains("verify")&&result.at("scripts").at("verify").at("allowed")!=result.at("allowed"))
        throw Error("EXECUTION_FAILED","Lua and graph disagree",{{"node_id","verify"}});
    return result;
}
J operation(const Path& root,const J& q) {
    J items=J::array();
    for(const auto& target:q.at("targets")) {
        auto id=name(target);
        auto item=one(root,id,q);
        item["graph_id"]=id;
        items.push_back(std::move(item));
    }
    return {{"items",items}};
}
}
