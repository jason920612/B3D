#include "hud.hpp"
#include <xinput.h>
#include <algorithm>
#include <cmath>
#include <set>
#include <format>
#include <fstream>
#pragma comment(lib,"xinput9_1_0.lib")
#pragma comment(lib,"user32.lib")
#pragma comment(lib,"gdi32.lib")

namespace b3d::play {
namespace {
J command(const std::string& name,J value) {
    return {{"action",name},{"value",std::move(value)}};
}
void override_keys(std::map<std::string,int>& mapping,const J& table,bool pad) {
    if (!table.is_object()) throw Error("INVALID_ARGUMENT","Expected a button mapping");
    for (auto& [name,value]:table.items()) {
        if (!mapping.contains(name) || !value.is_number_integer() || value<1 || value>(pad?65535:255))
            throw Error("INVALID_ARGUMENT","Invalid binding",{{"field",name}});
        int v=value;
        if (pad && ((v&(v-1)) || (v&0xc00))) throw Error("INVALID_ARGUMENT","Invalid XInput button",{{"field",name}});
        mapping[name]=v;
    }
    std::set<int> used;
    for (auto& [name,value]:mapping) if (!used.emplace(value).second)
        throw Error("INVALID_ARGUMENT","Conflicting bindings",{{"field",name},{"value",value}});
}
}

Device::Device() {
    std::wstring executable(32768,L'\0');
    auto length=GetModuleFileNameW(nullptr,executable.data(),static_cast<DWORD>(executable.size()));
    if (!length || length>=executable.size()) throw Error("NOT_FOUND","Cannot resolve input profile directory");
    executable.resize(length);
    auto profile=Path(executable).parent_path()/"controls.json";
    if (!std::filesystem::exists(profile)) {
        configure(J::object());
        return;
    }
    std::ifstream file(profile,std::ios::binary);
    if (!file || std::filesystem::file_size(profile)>16384)
        throw Error("INVALID_ARGUMENT","Cannot read controls.json (16 KiB limit)");
    try { configure(J::parse(file)); }
    catch (const J::exception&) { throw Error("INVALID_ARGUMENT","Malformed controls.json"); }
}

void Device::configure(const J& p) {
    if (!p.is_object()) throw Error("INVALID_ARGUMENT","Expected an input profile");
    for (auto& [k,v]:p.items())
        if (k!="keys" && k!="buttons" && k!="deadzone" && k!="mouse_sensitivity")
            throw Error("INVALID_ARGUMENT","Unknown input profile field",{{"field",k}});
    std::map<std::string,int> keys={{"forward",'W'},{"backward",'S'},{"left",'A'},{"right",'D'},
        {"interact",'E'},{"jump",VK_SPACE},{"pause",VK_ESCAPE},{"retry",'R'},{"inventory",'I'},
        {"quest",'Q'},{"settings",'O'},{"cancel",'C'},{"previous",VK_UP},{"next",VK_DOWN},{"confirm",VK_RETURN}};
    std::map<std::string,int> buttons={{"interact",XINPUT_GAMEPAD_X},{"jump",XINPUT_GAMEPAD_A},
        {"pause",XINPUT_GAMEPAD_START},{"retry",XINPUT_GAMEPAD_Y},{"cancel",XINPUT_GAMEPAD_B},
        {"previous",XINPUT_GAMEPAD_DPAD_UP},{"next",XINPUT_GAMEPAD_DPAD_DOWN},
        {"inventory",XINPUT_GAMEPAD_DPAD_LEFT},{"quest",XINPUT_GAMEPAD_DPAD_RIGHT},{"settings",XINPUT_GAMEPAD_BACK}};
    override_keys(keys,p.value("keys",J::object()),false);
    override_keys(buttons,p.value("buttons",J::object()),true);
    if ((p.contains("deadzone") && !p.at("deadzone").is_number()) ||
        (p.contains("mouse_sensitivity") && !p.at("mouse_sensitivity").is_number()))
        throw Error("INVALID_ARGUMENT","Expected numeric input settings");
    auto dz=p.value("deadzone",.18), sensitivity=p.value("mouse_sensitivity",.0025);
    if (!(dz>=0 && dz<1 && sensitivity>0 && sensitivity<=.1)) throw Error("INVALID_ARGUMENT","Invalid input settings");
    keys_=std::move(keys);
    buttons_=std::move(buttons);
    sensitivity_=sensitivity;
    deadzone_=dz;
    reset();
}

void Device::reset() {
    held_.fill(false);
    pressed_.fill(false);
    dx_=dy_=0;
    pad_=0;
}
void Device::message(HWND window,UINT msg,WPARAM wp,LPARAM lp) {
    if (msg==WM_KILLFOCUS) {
        reset();
        focused_=false;
        disconnect_reason="focus_lost";
    } else if (msg==WM_SETFOCUS) {
        focused_=true;
        disconnect_reason.clear();
    } else if ((msg==WM_KEYDOWN || msg==WM_KEYUP) && focused_ && wp<256) {
        if (msg==WM_KEYDOWN && !(lp&(1LL<<30))) {
            pressed_[wp]=true;
            held_[wp]=true;
        } else if (msg==WM_KEYUP) held_[wp]=false;
    } else if (msg==WM_INPUT && focused_ && GET_RAWINPUT_CODE_WPARAM(wp)==RIM_INPUT &&
               GetForegroundWindow()==window) {
        RAWINPUT input{};
        UINT size=sizeof(input);
        if (GetRawInputData(reinterpret_cast<HRAWINPUT>(lp),RID_INPUT,&input,&size,sizeof(RAWINPUTHEADER))==size &&
            input.header.dwType==RIM_TYPEMOUSE && !(input.data.mouse.usFlags&MOUSE_MOVE_ABSOLUTE)) {
            dx_+=input.data.mouse.lLastX;
            dy_+=input.data.mouse.lLastY;
        }
    }
}

J Device::sample(HWND window,const J& obs) {
    if (!mouse_ && window) {
        RAWINPUTDEVICE device{1,2,0,nullptr};
        mouse_=RegisterRawInputDevices(&device,1,sizeof(device))!=FALSE;
    }
    if (!focused_ || (window && GetForegroundWindow()!=window)) return J::array();
    const auto& ui=obs.at("ui");
    const auto mode=ui.at("context").get<std::string>();
    XINPUT_STATE state{};
    const bool connected=XInputGetState(0,&state)==ERROR_SUCCESS;
    auto& pad=state.Gamepad;
    if (connected_ && !connected) {
        reset();
        connected_=false;
        disconnect_reason="device_removed";
        return J::array();
    }
    connected_=connected;
    if (context_!=mode) {
        if (!context_.empty()) {
            reset();
            pad_=pad.wButtons;
        }
        focus_=0;
        context_=mode;
    }
    const auto keys=pressed_;
    pressed_.fill(false);
    const auto taps=pad.wButtons & ~pad_;
    pad_=pad.wButtons;
    auto tap=[&](const char* name) {
        return keys[keys_.at(name)] || (buttons_.contains(name) && (buttons_.at(name)&taps));
    };
    auto down=[&](const char* name) {
        return held_[keys_.at(name)] || tap(name) || (buttons_.contains(name) && (buttons_.at(name)&pad_));
    };
    auto stick=[&](SHORT v) {
        double n=v/(v<0?32768.:32767.);
        return std::copysign(std::max(0.,std::abs(n)-deadzone_)/(1-deadzone_),n);
    };
    auto clamp=[](double v) { return std::clamp(v,-1.,1.); };
    const int mx=dx_,my=dy_;
    dx_=dy_=0;
    auto select=[](const auto& id) { return J::array({command("ui",id)}); };
    if (tap("pause")) return select(obs.value("paused",false)?"resume":"pause");
    if (obs.value("paused",false) || mode=="dialogue") {
        auto& ids=ui.at("buttons");
        if (tap("next") || tap("backward")) focus_=(focus_+1)%ids.size();
        if (tap("previous") || tap("forward")) focus_=(focus_+ids.size()-1)%ids.size();
        if (tap("cancel")) return select(mode=="dialogue"?"decline":mode=="pause"?"resume":"back");
        if (tap("confirm") || tap("interact") || tap("jump")) return select(ids.at(focus_));
        return J::array();
    }
    for (auto name:{"inventory","quest","retry","settings"}) if (tap(name)) return select(name);
    if (tap("cancel") && obs.value("stage","")=="repairing") return select("cancel");
    auto& opts=ui.at("options");
    auto scale=opts.value("sensitivity",1.);
    auto look=[&](double v){ return std::clamp(v*scale,-max_look_rad,max_look_rad); };
    double yaw=look(-mx*sensitivity_-stick(pad.sThumbRX)*.055);
    double pitch=look((-my*sensitivity_+stick(pad.sThumbRY)*.045)*(opts.value("invert",false)?-1.:1.));
    double x=clamp(down("right")-down("left")+stick(pad.sThumbLX));
    double y=clamp(down("forward")-down("backward")+stick(pad.sThumbLY));
    J out=J::array();
    if (mode=="vehicle") {
        out.push_back(command("drive",clamp(y+(pad.bRightTrigger-pad.bLeftTrigger)/255.)));
        out.push_back(command("steer",-x));
        out.push_back(command("brake",down("jump")?1.:0.));
    } else {
        auto length=std::hypot(x,y);
        if (length>1.) { x/=length+1e-12; y/=length+1e-12; }
        if (length>0) out.push_back(command("move",{x,y}));
        if (tap("jump")) out.push_back(command("jump",true));
    }
    if (yaw!=0 || pitch!=0) out.push_back(command("look",{yaw,pitch}));
    if (tap("interact")) out.push_back(command("interact",true));
    return out;
}
}

namespace b3d::play {
namespace {
std::wstring label(const std::string& id) {
    static const std::map<std::string,std::wstring> labels={
        {"keeper",L"守塔人"},{"warehouse_door",L"倉庫門"},{"fuse",L"保險絲"},{"car",L"車輛"},
        {"tower_parking",L"燈塔停車區"},{"tower_door",L"燈塔門"},{"panel",L"配電盤"},{"harbor",L"港口"},
        {"available",L"找守塔人交談"},{"accepted",L"跳過路障，進倉庫取保險絲"},{"equipped",L"到燈塔恢復供電"},
        {"repairing",L"保持面向配電盤"},{"completed",L"燈塔已復電 ‧ 可自由探索"},
        {"accept",L"接下維修"},{"decline",L"稍後再來"},{"pause",L"暫停"},{"resume",L"繼續遊戲"},
        {"inventory",L"背包"},{"quest",L"任務"},{"dialogue",L"守塔人"},{"settings",L"設定"},{"back",L"返回"},
        {"scale",L"介面大小"},{"subtitles",L"字幕"},{"sensitivity",L"靈敏度"},{"invert",L"反轉上下"},
        {"clear",L"晴天"},{"rain",L"陣雨"},{"dusk",L"黃昏"},{"night",L"夜間"},{"sunset",L"日落"},
        {"entered",L"已上車"},{"exited",L"已下車"},
        {"water",L"落水了，已返回檢查點"},{"retry",L"已返回檢查點"},
        {"seat_occupied",L"駕駛座已有人"},{"fuse_required",L"請先取得保險絲"},
        {"need_fuse",L"請先取得保險絲"},
        {"vehicle_moving",L"車速過快，請先煞停"},{"unsafe_exit",L"無安全出口，請移車"},
        {"beacon_on",L"［啟動聲］燈塔恢復供電"},{"already_completed",L"燈塔已復電"},
        {"no_target",L"靠近目標並對準準星"},{"lost_target",L"已離開目標"},
        {"ground_required",L"請先落地"},{"cancelled",L"維修已中斷，保險絲仍在背包"},
        {"occluded",L"前方有遮擋，請先開門"},{"door_sealed",L"通道已封閉"},
        {"already_claimed",L"保險絲已取走"},{"quest_required",L"請先向守塔人接任務"}};
    if (auto it=labels.find(id);it!=labels.end()) return it->second;
    int length=MultiByteToWideChar(CP_UTF8,0,id.c_str(),-1,nullptr,0);
    if (!length) return L"";
    std::wstring text(length,L'\0');
    MultiByteToWideChar(CP_UTF8,0,id.c_str(),-1,text.data(),length);
    text.pop_back();
    return text;
}
}

void Device::draw(HDC dc,int width,int height,const J& obs) {
    if (!dc || width<160 || height<100) return;
    const auto& ui=obs.at("ui");
    const auto& opts=ui.at("options");
    const auto mode=ui.at("context").get<std::string>();
    const auto stage=obs.value("stage","");
    const auto weather=obs.value("weather","");
    const int f=std::max(8,static_cast<int>(std::min({width/43.,height/22.,height/39.*opts.value("scale",1.)})));
    const auto saved=SaveDC(dc);
    auto font=CreateFontW(-f,0,0,0,FW_SEMIBOLD,FALSE,FALSE,FALSE,DEFAULT_CHARSET,OUT_DEFAULT_PRECIS,
                          CLIP_DEFAULT_PRECIS,ANTIALIASED_QUALITY,DEFAULT_PITCH,L"Microsoft JhengHei UI");
    auto old=SelectObject(dc,font);
    SetBkMode(dc,TRANSPARENT);
    constexpr COLORREF paper=RGB(243,249,241),ink=RGB(10,32,46),gold=RGB(255,206,108),sea=RGB(78,223,203);
    auto fill=[&](int x,int y,int w,int h,COLORREF color) {
        RECT r{x,y,x+w,y+h};
        SetDCBrushColor(dc,color);
        FillRect(dc,&r,static_cast<HBRUSH>(GetStockObject(DC_BRUSH)));
    };
    auto line=[&](int x,int y,int w,const std::wstring& text,COLORREF color=RGB(243,249,241),UINT align=DT_CENTER) {
        RECT r{x,y,x+w,y+2*f};
        SetTextColor(dc,color);
        DrawTextW(dc,text.c_str(),-1,&r,DT_SINGLELINE|DT_VCENTER|DT_END_ELLIPSIS|DT_NOPREFIX|align);
    };
    auto key=[&](const char* action) {
        int vk=keys_.at(action);
        if (vk==VK_SPACE) return std::wstring(L"Space");
        if (vk==VK_ESCAPE) return std::wstring(L"Esc");
        wchar_t buffer[64]{};
        if (GetKeyNameTextW(static_cast<LONG>(MapVirtualKeyW(vk,MAPVK_VK_TO_VSC)<<16),buffer,64))
            return std::wstring(buffer);
        return std::to_wstring(vk);
    };
    int cx=width/2,cy=height/2;
    int panel=std::min(24*f,width/2-f);
    fill(f,f,panel,4*f,ink);
    fill(f,f,std::max(2,f/5),4*f,gold);
    line(2*f,f,panel-2*f,L"重新點亮燈塔   /   "+label(weather),gold,DT_LEFT);
    line(2*f,3*f,panel-2*f,label(stage),paper,DT_LEFT);
    int edge=width-f-panel;
    fill(edge,f,panel,4*f,ink);
    auto marker=obs.value("marker",J::object());
    auto angle=marker.value("bearing",0.);
    auto direction=std::abs(angle)<.08?L"直行":std::abs(angle)>2.95?L"後方":angle>0?L"向左":L"向右";
    line(edge,f,panel,std::format(L"{}   {}   {:.1f} m",label(marker.value("id","")),direction,marker.value("distance",0.)),sea);
    auto items=std::format(L"保險絲 × {}    獎勵 × {}",obs.value("fuses",0),obs.value("rewards",0));
    line(edge,3*f,panel,mode=="vehicle"?std::format(L"{:.0f} km/h",obs.value("speed_mps",0.)*3.6):items);
    if (obs.value("paused",false) || mode=="dialogue") {
        const auto& ids=ui.at("buttons");
        int top=cy-(4+static_cast<int>(ids.size()))*f;
        int x=cx-16*f;
        fill(x,top,32*f,(8+2*static_cast<int>(ids.size()))*f,ink);
        fill(x,top,32*f,2,gold);
        line(x,top,32*f,label(mode),gold);
        std::wstring detail=L"重新點亮燈塔";
        if (mode=="dialogue") detail=L"燈塔斷電了。能幫我從倉庫帶枚保險絲去修復嗎？";
        if (mode=="inventory") detail=items;
        if (mode=="quest") detail=label(stage)+L"    獎勵 × "+std::to_wstring(obs.value("rewards",0));
        if (mode=="settings") detail=L"選取項目即可切換設定";
        line(x,top+2*f,32*f,detail);
        int y=top+5*f;
        for (size_t i=0;i<ids.size();++i,y+=2*f) {
            auto id=ids[i].get<std::string>();
            auto text=label(id);
            if (id=="invert" || id=="subtitles") text+=opts.value(id,id=="subtitles")?L"   開":L"   關";
            if (id=="scale" || id=="sensitivity") text+=std::format(L"   {:.0f}%",100*opts.value(id,1.));
            bool focused=i==focus_;
            if (focused) fill(x+f,y,30*f,2*f,sea);
            line(x,y,32*f,(focused?L"›  ":L"")+text,focused?ink:paper);
        }
        line(x,y+f,32*f,L"↑ ↓ 選擇    Enter 確認    "+key("cancel")+L" 返回",gold);
    } else {
        const auto target=obs.value("target","");
        fill(cx-f/2,cy-2,f,4,ink);
        fill(cx-2,cy-f/2,4,f,ink);
        fill(cx-f/2,cy-1,f,2,paper);
        fill(cx-1,cy-f/2,2,f,paper);
        std::wstring prompt;
        if (mode=="vehicle") prompt=key("interact")+L"  停穩後下車";
        else if (!target.empty()) prompt=key("interact")+L"  "+label(target);
        else if (obs.value("blocked",false)) prompt=key("jump")+L"  跳越障礙";
        if (stage=="repairing") {
            double progress=std::clamp(obs.value("repair_ticks",0.)/std::max(1.,obs.value("repair_duration",120.)),0.,1.);
            prompt=std::format(L"維修中  {:.0f}%    {}  中斷",progress*100,key("cancel"));
            fill(cx-8*f,cy+4*f,16*f,f/4,ink);
            fill(cx-8*f,cy+4*f,static_cast<int>(16*f*progress),f/4,sea);
        }
        if (!prompt.empty()) {
            // Keep the keeper's face visible while the player aims at him.
            const bool talking=target=="keeper";
            const int top=talking?std::min(height*7/10,height-9*f):cy+2*f;
            const int half=talking?6*f:8*f;
            fill(cx-half,top,2*half,2*f,ink);
            line(cx-half,top,2*half,prompt,gold);
        }
        auto hint=obs.value("hint","");
        if (opts.value("subtitles",true) && !hint.empty()) {
            fill(cx-14*f,height-6*f,28*f,2*f,ink);
            auto subtitle=hint=="accept"?L"已接下燈塔維修任務":
                          hint=="decline"?L"暫不接任務":label(hint);
            line(cx-14*f,height-6*f,28*f,subtitle);
        }
        auto guide=key("forward")+key("left")+key("backward")+key("right")+
            (mode=="vehicle"?L" 駕駛   ":L" 移動   ")+key("jump")+(mode=="vehicle"?L" 煞車   ":L" 跳躍   ")+
            key("interact")+L" 互動   "+key("retry")+L" 重試   "+key("pause")+L" 選單";
        fill(cx-20*f,height-3*f,40*f,2*f,ink);
        line(cx-20*f,height-3*f,40*f,guide);
    }
    SelectObject(dc,old);
    DeleteObject(font);
    if (saved) RestoreDC(dc,saved);
}
}
