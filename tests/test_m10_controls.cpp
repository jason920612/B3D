#include "../game/play/controls.hpp"
#ifdef _WIN32
#include "../game/play/hud.hpp"
#endif
#include <cassert>
#include <iostream>

using namespace b3d;
using namespace b3d::play;

template<typename F> void denied(const std::string& code,F fn) {
    try { fn(); } catch (const Error& e) { assert(e.code==code); return; }
    assert(false);
}
J action(std::string name,J value) {
    return J::array({{{"action",name},{"value",value}}});
}
int main() {
    J s={{"tick",0},{"player_id","p1"},{"driving",false},{"paused",false},{"events",J::array()}};
    J bind={{"player_id","p1"},{"controller","cli"},{"until_tick",300}};
    auto send=[&](int seq,int tick,J actions,const std::string& caller="local") {
        return submit_input(s,{{"player_id","p1"},{"input_seq",seq},{"target_tick",tick},{"actions",actions}},caller);
    };
    auto step=[&] {
        s["tick"]=s.at("tick").get<int>()+1;
        return take_actions(s);
    };
    auto jump=action("jump",true);
    denied("PERMISSION_DENIED",[&]{send(1,1,jump);});
    assert(bind_player(s,bind,"local").at("next_input_seq")==1);
    denied("PERMISSION_DENIED",[&]{send(1,1,jump,"other");});
    denied("INVALID_ARGUMENT",[&]{send(1,121,jump);});
    denied("INVALID_ARGUMENT",[&]{send(1,1,action("drive",.5));});
    denied("INVALID_ARGUMENT",[&]{send(1,1,action("move",{1,1}));});
    denied("INVALID_ARGUMENT",[&]{send(1,1,action("ui","accept"));});
    denied("INVALID_ARGUMENT",[&]{send(1,1,J::array({jump[0],jump[0]}));});
    auto receipt=send(1,1,jump);
    assert(send(1,1,jump)==receipt);
    denied("IDEMPOTENCY_CONFLICT",[&]{send(1,1,action("jump",false));});
    denied("INVALID_ARGUMENT",[&]{send(2,1,jump);});
    send(2,2,jump);
    assert(step()==jump);
    assert(step().empty());
    assert(step().empty());
    denied("INVALID_ARGUMENT",[&]{send(3,3,jump);});
    send(3,4,jump);
    assert(step()==jump);
    send(4,5,jump);
    denied("PERMISSION_DENIED",[&]{bind_player(s,bind,"local");});
    bind["handoff"]=true;
    bind["until_tick"]=6;
    bind["controller"]="bot";
    denied("PERMISSION_DENIED",[&]{bind_player(s,bind,"other");});
    assert(bind_player(s,bind,"local").at("next_input_seq")==5);
    assert(s.at("receipts").at("4").at("result")=="revoked");
    assert(step().empty());
    send(5,6,jump);
    s["driving"]=true;
    assert(step().empty());
    assert(s.at("receipts").at("5").at("result")=="rejected");
    assert(step().empty());
    assert(!s.at("controls").contains("caller"));
    assert(handle_menu(s,action("ui","pause")) && s.at("paused"));
    assert(handle_menu(s,action("ui","settings")));
    assert(handle_menu(s,action("ui","scale")));
    assert(ui_tree(s).at("options").at("scale")==1.25);
    assert(handle_menu(s,action("ui","resume")) && !s.at("paused"));
    assert(!handle_menu(s,J::array()));

#ifdef _WIN32
    Device d;
    denied("INVALID_ARGUMENT",[&]{d.configure({{"keys",{{"jump",int('W')}}}});});
    denied("INVALID_ARGUMENT",[&]{d.configure({{"buttons",{{"jump",0x4000}}}});});
    d.configure({{"keys",{{"jump",int('F')}}},{"buttons",{{"jump",0x4000},{"interact",0x1000}}}});
    s["driving"]=false;
    s["ui"]=ui_tree(s);
    d.message(nullptr,WM_KEYDOWN,'F',0);
    d.message(nullptr,WM_KEYUP,'F',0);
    assert(d.sample(nullptr,s)==jump);
    assert(d.sample(nullptr,s).empty());
    d.message(nullptr,WM_KEYDOWN,'W',0);
    d.message(nullptr,WM_KILLFOCUS,0,0);
    assert(d.sample(nullptr,s).empty() && d.disconnect_reason=="focus_lost");
    d.message(nullptr,WM_SETFOCUS,0,0);
    assert(d.sample(nullptr,s).empty());

    HDC dc=CreateCompatibleDC(nullptr);
    HBITMAP bmp=CreateBitmap(960,540,1,32,nullptr);
    HGDIOBJ old=SelectObject(dc,bmp);
    assert(dc && bmp && old);
    d.draw(dc,960,540,s);
    assert(GetPixel(dc,480,270)==RGB(243,249,241));
    SelectObject(dc,old);
    DeleteObject(bmp);
    DeleteDC(dc);
    std::cout<<"M10 device messages and offscreen HUD passed\n";
#endif
    std::cout<<"M10 control scheduling passed\n";
}
