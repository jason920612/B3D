#include "controls.hpp"
#include <algorithm>
#include <cmath>
#include <limits>
#include <set>

namespace b3d::play {
namespace {
void require(bool ok, const std::string& field) {
    if (!ok) throw Error("INVALID_ARGUMENT","Invalid player input",{{"field",field}});
}
void authorize(bool ok) {
    if (!ok) throw Error("PERMISSION_DENIED","Player control is not granted");
}
void fields(const J& p, std::initializer_list<std::string_view> allowed) {
    require(p.is_object(),"parameters");
    for (auto& [k,v]:p.items())
        require(std::find(allowed.begin(),allowed.end(),k)!=allowed.end(),k);
}
Tick number(const J& p,const char* k) {
    require(p.contains(k) && p.at(k).is_number_integer() && p.at(k)>0 &&
            p.at(k).get<Tick>()<std::numeric_limits<Tick>::max(),k);
    return p.at(k).get<Tick>();
}
bool axis(const J& x,double low=-1,double high=1) {
    return x.is_number() && x.get<double>()>=low && x.get<double>()<=high;
}
std::string context(const J& s) {
    if (s.value("paused",false)) return s.value("menu","pause");
    if (s.value("dialogue",false)) return "dialogue";
    return s.value("driving",false)?"vehicle":"foot";
}
std::vector<std::string> buttons(const J& s) {
    if (s.value("paused",false)) {
        if (context(s)=="settings") return {"scale","subtitles","invert","sensitivity","back","resume"};
        if (context(s)!="pause") return {"back","resume"};
        return {"resume","inventory","quest","settings"};
    }
    if (s.value("dialogue",false)) return {"accept","decline","pause"};
    std::vector<std::string> ids{"pause","inventory","quest","settings","retry"};
    if (s.value("stage","")=="repairing") ids.push_back("cancel");
    if (s.value("stage","")=="accepted" && !s.value("driving",false)) ids.push_back("pickup");
    return ids;
}
bool repair_allowed(const J& s) {
    return context(s)=="foot" && s.value("stage","")=="equipped" && s.value("fuses",0)>0;
}
void validate(const J& s,const J& actions) {
    require(actions.is_array() && actions.size()<=9,"actions");
    const auto mode=context(s);
    std::set<std::string> seen;
    for (const auto& a:actions) {
        fields(a,{"action","value"});
        require(a.contains("action") && a.at("action").is_string() && a.contains("value"),"actions");
        const auto name=a.at("action").get<std::string>();
        const auto& v=a.at("value");
        require(seen.emplace(name).second,"actions.duplicate");
        if (name=="ui") {
            auto ids=buttons(s);
            require(actions.size()==1 && v.is_string() &&
                    std::find(ids.begin(),ids.end(),v.get_ref<const std::string&>())!=ids.end(),"ui");
            continue;
        }
        require(mode=="foot" || mode=="vehicle","actions.context");
        if (name=="move" || name=="look") {
            require(v.is_array() && v.size()==2 && axis(v[0]) && axis(v[1]),name);
            if (name=="move") require(mode=="foot" && std::hypot(v[0].get<double>(),v[1].get<double>())<=1,name);
            else require(axis(v[0],-max_look_rad,max_look_rad) && axis(v[1],-max_look_rad,max_look_rad),name);
        } else if (name=="drive" || name=="steer" || name=="brake") {
            require(mode=="vehicle" && axis(v,name=="brake"?0:-1),name);
        } else if (name=="jump" || name=="interact") {
            require(v.is_boolean() && (name=="interact" || mode=="foot"),name);
        } else if (name=="ability") {
            require(v=="repair" && repair_allowed(s),name);
        } else require(false,"actions.action");
    }
}
void check_player(const J& s,const J& p,const std::string& caller) {
    require(p.contains("player_id") && p.at("player_id").is_string(),"player_id");
    authorize(!caller.empty() && p.at("player_id")==s.at("player_id"));
    if (p.contains("schema_version"))
        require(p.at("schema_version").is_number_integer() && p.at("schema_version")==1,"schema_version");
}
}

void release(J& s,std::string reason) {
    if (!s.contains("controls") || !s.at("controls").contains("caller")) return;
    auto& c=s.at("controls");
    for (auto& [tick,key]:c.at("queue").items()) {
        auto& r=s.at("receipts").at(key.get<std::string>());
        r["result"]="revoked";
        r["reason"]=reason;
    }
    c["history"].push_back({{"tick",s.at("tick")},{"controller",c.at("controller")},{"reason",reason}});
    c["queue"]=J::object();
    c["held"]=J::object();
    c.erase("caller");
    c.erase("controller");
    c.erase("until_tick");
    s["input_seq"]=0;
}

J bind_player(J& s,const J& p,const std::string& caller) {
    fields(p,{"player_id","controller","until_tick","handoff","schema_version"});
    check_player(s,p,caller);
    require(p.contains("controller"),"controller");
    const auto& source=p.at("controller");
    require(source=="cli" || source=="device" || source=="bot" || source=="replay","controller");
    const auto end=number(p,"until_tick");
    const auto now=s.at("tick").get<Tick>();
    require(end>now,"until_tick");
    require(!p.contains("handoff") || p.at("handoff").is_boolean(),"handoff");
    auto& c=s["controls"];
    if (c.contains("caller")) {
        if (now>=c.at("until_tick").get<Tick>()) release(s,"expired");
        else {
            authorize(p.value("handoff",false) && c.at("caller")==caller);
            release(s,"handoff");
        }
    }
    c["controller"]=source;
    c["caller"]=caller;
    c["until_tick"]=end;
    c["queue"]=J::object();
    c["held"]=J::object();
    if (!c.contains("next_input_seq")) c["next_input_seq"]=1;
    c["history"].push_back({{"tick",now},{"controller",source},{"reason","bound"}});
    return {{"player_id",p.at("player_id")},{"controller",source},{"until_tick",end},{"effective_tick",now+1},
            {"next_input_seq",c.at("next_input_seq")},{"future_window",input_window}};
}

J submit_input(J& s,const J& p,const std::string& caller) {
    fields(p,{"player_id","input_seq","target_tick","actions","schema_version"});
    check_player(s,p,caller);
    const auto seq=number(p,"input_seq");
    const auto key=std::to_string(seq);
    if (s.contains("receipts") && s.at("receipts").contains(key)) {
        auto& r=s.at("receipts").at(key);
        authorize(r.at("caller")==caller);
        if (r.at("request")!=p)
            throw Error("IDEMPOTENCY_CONFLICT","Input sequence reused with different data",{{"input_seq",seq}});
        return r.at("response");
    }
    authorize(s.contains("controls") && s.at("controls").value("caller","")==caller);
    auto& c=s.at("controls");
    const auto now=s.at("tick").get<Tick>();
    authorize(now<c.at("until_tick").get<Tick>());
    const auto target=number(p,"target_tick");
    auto latest=std::min(c.at("until_tick").get<Tick>(),now+std::min(input_window,std::numeric_limits<Tick>::max()-now));
    if (target<=now || target>latest)
        throw Error("INVALID_ARGUMENT","Tick outside input window",{{"field","target_tick"},{"first",now+1},{"last",latest}});
    const auto slot=std::to_string(target);
    require(c.at("next_input_seq")==seq,"input_seq");
    require(!c.at("queue").contains(slot),"target_tick");
    require(p.contains("actions"),"actions");
    validate(s,p.at("actions"));
    J result={{"accepted",true},{"input_seq",seq},{"target_tick",target},{"player_id",p.at("player_id")}};
    s["receipts"][key]={{"request",p},{"caller",caller},{"controller",c.at("controller")},
                        {"response",result},{"result","scheduled"}};
    c["queue"][slot]=key;
    c["next_input_seq"]=seq+1;
    return result;
}

J take_actions(J& s) {
    s["input_seq"]=0;
    if (!s.contains("controls") || !s.at("controls").contains("caller")) return J::array();
    auto& c=s.at("controls");
    const auto now=s.at("tick").get<Tick>();
    if (now>c.at("until_tick").get<Tick>()) {
        release(s,"expired");
        return J::array();
    }
    const auto slot=std::to_string(now);
    auto& queue=c.at("queue");
    J held=J::object(), actions=J::array();
    if (queue.contains(slot)) {
        const auto key=queue.at(slot).get<std::string>();
        queue.erase(slot);
        auto& r=s.at("receipts").at(key);
        auto& p=r.at("request");
        s["input_seq"]=p.at("input_seq");
        try {
            validate(s,p.at("actions"));
            for (const auto& a:p.at("actions")) {
                auto name=a.at("action").get<std::string>();
                if (name=="jump" || name=="interact") {
                    held[name]=a.at("value");
                    if (!a.at("value").get<bool>() || c.at("held").value(name,false)) continue;
                }
                actions.push_back(a);
            }
            r["result"]="applied";
        } catch (const Error&) {
            r["result"]="rejected";
            r["reason"]="context_changed";
            s["events"].push_back({{"event_id","input."+key},{"type","input.rejected"},{"tick",now},
                {"input_seq",p.at("input_seq")},{"player_id",p.at("player_id")},{"reason","context_changed"}});
        }
        r["actions"]=actions;
    }
    c["held"]=std::move(held);
    return actions;
}

bool handle_menu(J& s,const J& actions) {
    const bool paused=s.value("paused",false);
    for (const auto& a:actions) {
        if (a.at("action")!="ui") continue;
        const auto& id=a.at("value");
        if (id=="resume") {
            s["paused"]=false;
            s["menu"]="";
        } else if (id=="pause" || id=="back" || id=="inventory" || id=="quest" || id=="settings") {
            s["paused"]=true;
            s["menu"]=id=="back"?J("pause"):id;
        } else if (paused && context(s)=="settings") {
            auto& opts=s["ui_options"];
            if (opts.is_null()) opts=J::object();
            if (id=="scale") opts["scale"]=opts.value("scale",1.)>=1.5?1.:opts.value("scale",1.)+.25;
            if (id=="sensitivity") opts["sensitivity"]=opts.value("sensitivity",1.)>=2.?.5:opts.value("sensitivity",1.)+.5;
            if (id=="invert") opts["invert"]=!opts.value("invert",false);
            if (id=="subtitles") opts["subtitles"]=!opts.value("subtitles",true);
        }
    }
    return paused || s.value("paused",false);
}
}

namespace b3d::play {
J ui_tree(const J& s) {
    const auto mode=context(s);
    J nodes=J::array();
    auto add=[&](const std::string& id,const char* role,const std::string& binding,
                 const char* anchor,const J& actions=J::array()) {
        nodes.push_back({{"id",id},{"role",role},{"text_key","island."+id},{"binding",binding},
            {"layout",{{"anchor",anchor},{"order",nodes.size()}}},{"actions",actions},{"focus",J::object()}});
    };
    add("hud","status","stage","top_left");
    add("waypoint","navigation","marker","top_center");
    add("weather","status","weather","top_right");
    add("caption","subtitle","hint","bottom_center");
    add("inventory.count","status","fuses","top_right");
    add("quest.reward","status","rewards","top_right");
    if (s.value("stage","")=="repairing") add("repair.progress","progressbar","repair_ticks","center");
    if (mode=="vehicle") add("speed","meter","speed_mps","bottom_right");
    if (mode=="foot" || mode=="vehicle") {
        J inputs=mode=="vehicle"?J::array({"drive","steer","brake"}):J::array({"move","jump"});
        inputs.push_back("look");
        inputs.push_back("interact");
        add("aim","crosshair","target","center",inputs);
        if (repair_allowed(s)) add("repair","button","target","center",J::array({{{"action","ability"},{"value","repair"}}}));
    } else add(mode,"dialog",mode=="dialogue"?"dialogue":"menu","center");
    auto ids=buttons(s);
    for (size_t i=0;i<ids.size();++i) {
        const auto& id=ids[i];
        add("ui."+id,"button",mode=="settings"?"ui_options."+id:"menu","center",
            J::array({{{"action","ui"},{"value",id}}}));
        nodes.back()["focus"]={{"previous","ui."+ids[(i+ids.size()-1)%ids.size()]},
                               {"next","ui."+ids[(i+1)%ids.size()]}};
    }
    return {{"schema_version",1},{"context",mode},{"nodes",std::move(nodes)},{"buttons",ids},
            {"options",s.value("ui_options",J::object())}};
}
}
