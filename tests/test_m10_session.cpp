#include "play/module.hpp"
#include <cassert>

using namespace b3d;
int main() {
    auto root=std::filesystem::temp_directory_path()/("b3d-m10-"+uuid());
    auto call=[&](const std::string& op,const std::string& id,J p=J::object()) {
        return play::operation(root,{{"operation","game."+op},{"targets",{id}},{"parameters",p}});
    };
    auto a=call("play.start","coast").at("instance_id").get<std::string>();
    auto b=call("play.start","coast").at("instance_id").get<std::string>();
    assert(a!=b);
    J bind={{"player_id","p1"},{"controller","cli"},{"until_tick",40}};
    auto bound=call("player.bind",a,bind);
    assert(bound.at("next_input_seq")==1);
    J input={{"player_id","p1"},{"input_seq",1},{"target_tick",1},
             {"actions",J::array({{{"action","ui"},{"value","pause"}}})}};
    assert(call("input.submit",a,input).at("accepted")==true);
    auto paused=call("play.step",a,{{"ticks",1}});
    assert(paused.at("tick")==0 && paused.at("observation").at("paused")==true);
    input["input_seq"]=2;
    input["actions"][0]["value"]="resume";
    call("input.submit",a,input);
    assert(call("play.step",a,{{"ticks",1}}).at("tick")==0);
    input["input_seq"]=3;
    input["actions"][0]={{"action","interact"},{"value",true}};
    call("input.submit",a,input);
    auto dialogue=call("play.step",a,{{"ticks",1}});
    assert(dialogue.at("observation").at("dialogue")==true);
    auto saved=call("play.save",a);
    auto c=call("play.restore",saved.at("snapshot_id")).at("instance_id").get<std::string>();
    assert(c!=a && play::read_session(root,c).at("dialogue")==true);
    try {
        call("input.submit",c,input);
        assert(false);
    } catch(const Error& e) {assert(e.code=="PERMISSION_DENIED");}
    assert(call("player.bind",c,bind).at("next_input_seq")==4);
    call("play.stop",a);
    assert(play::read_session(root,b).at("tick")==0);
    assert(play::read_session(root,c).at("stopped")==false);
    std::filesystem::remove_all(root);
}
