#include "module.hpp"
#include "controls.hpp"
#include "trace.hpp"
#include "save.hpp"
#include "island.hpp"
#include "frame.hpp"
#include "audio/island.hpp"
#include "assets/loader.hpp"
#include "src/platform.hpp"
#include "src/fixed_rate.hpp"
#ifdef B3D_HAS_WORLD
#include "world/stream.hpp"
#endif
#include <SDL2/SDL.h>
#include <bitset>
#include <chrono>
#include <cmath>
#include <memory>
#include <optional>
#include <span>

namespace b3d::play {
namespace {
constexpr int width=960, height=540;
void check(bool ok) {
    if(!ok) throw Error("CAPABILITY_UNAVAILABLE","SDL2 player unavailable",{{"reason",SDL_GetError()}});
}
struct Runtime {
    Runtime() { check(SDL_Init(SDL_INIT_VIDEO|SDL_INIT_GAMECONTROLLER)==0); }
    ~Runtime() { SDL_Quit(); }
};
struct Speaker {
    SDL_AudioDeviceID device{};
    Speaker() {
        if(SDL_InitSubSystem(SDL_INIT_AUDIO)!=0) return;
        SDL_AudioSpec format{};
        format.freq=48000;
        format.channels=2;
        format.format=AUDIO_F32SYS;
        format.samples=1024;
        device=SDL_OpenAudioDevice(nullptr,0,&format,nullptr,0);
        if(device) SDL_PauseAudioDevice(device,0);
    }
    ~Speaker() { if(device) SDL_CloseAudioDevice(device); }
    bool queue(std::span<const float> block) {
        // Limit queued audio to six simulation ticks after a slow render.
        if(SDL_GetQueuedAudioSize(device)>=6*block.size_bytes()) return false;
        return SDL_QueueAudio(device,block.data(),static_cast<Uint32>(block.size_bytes()))==0;
    }
};

// Compact 5x7 glyphs keep the HUD independent of the desktop font collection.
void hud(SDL_Renderer* renderer,const J& o,size_t selection,const std::string& notice) {
    constexpr std::string_view alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789->+.";
    constexpr unsigned char columns[][5]={
        {126,9,9,9,126},{127,73,73,73,54},{62,65,65,65,34},{127,65,65,34,28},{127,73,73,73,65},
        {127,9,9,9,1},{62,65,73,73,122},{127,8,8,8,127},{65,65,127,65,65},{32,64,65,63,1},
        {127,8,20,34,65},{127,64,64,64,64},{127,2,12,2,127},{127,4,8,16,127},{62,65,65,65,62},
        {127,9,9,9,6},{62,65,81,33,94},{127,9,25,41,70},{38,73,73,73,50},{1,1,127,1,1},
        {63,64,64,64,63},{31,32,64,32,31},{63,64,56,64,63},{99,20,8,20,99},{3,4,120,4,3},{97,81,73,69,67},
        {62,81,73,69,62},{0,66,127,64,0},{98,81,73,73,70},{34,65,73,73,54},{24,20,18,127,16},
        {39,69,69,69,57},{62,73,73,73,48},{1,113,9,5,3},{54,73,73,73,54},{6,73,73,73,62},
        {8,8,8,8,8},{0,65,34,20,8},{8,8,62,8,8},{0,96,96,0,0}
    };
    static_assert(std::size(columns)==alphabet.size());
    auto& ui=o.at("ui");
    auto& opts=ui.at("options");
    int scale=opts.value("scale",1.)>1?3:2;
    auto text=[&](int x,int y,const std::string& label,bool accent=false) {
        SDL_Rect panel{x-8,y-6,int(label.size())*6*scale+14,7*scale+12};
        SDL_SetRenderDrawColor(renderer,9,25,39,205);
        SDL_RenderFillRect(renderer,&panel);
        SDL_SetRenderDrawColor(renderer,255,accent?201:250,accent?84:228,255);
        for(char c:label) {
            size_t index=alphabet.find(c>='a'&&c<='z'?c-32:c);
            if(index!=alphabet.npos) for(int i=0;i<5;++i) for(int j=0;j<7;++j)
                if(columns[index][i]&(1<<j)) {
                    SDL_Rect dot{x+scale*i,y+scale*j,scale,scale};
                    SDL_RenderFillRect(renderer,&dot);
                }
            x+=6*scale;
        }
    };
    const auto& marker=o.at("marker");
    double bearing=marker.at("bearing");
    text(24,24,"Island  -  "+o.value("stage",""));
    text(24,60,marker.value("id","")+"  "+std::to_string(std::lround(marker.at("distance").get<double>()))+
         "m  "+(bearing>.12?"left":bearing<-.12?"right":"ahead"),true);
    text(24,96,"Fuse "+o.at("fuses").dump()+"  Reward "+o.at("rewards").dump()+"  "+o.value("weather",""));
    if(!notice.empty()) text(24,422,notice,true);
    auto mode=ui.value("context","");
    if(mode=="dialogue"||o.value("paused",false)) {
        const int x=mode=="dialogue"?24:336;
        text(x,156,mode=="dialogue"?"Relight the tower":mode,true);
        int i=0;
        for(auto& id:ui.at("buttons")) {
            std::string name=id.get<std::string>();
            bool current=size_t(i)==selection;
            text(x,196+36*i,(current?"> ":"  ")+name+(opts.contains(name)?" "+opts.at(name).dump():""),current);
            ++i;
        }
        text(24,498,"W S  select    Enter  confirm    Q  back");
    } else {
        SDL_SetRenderDrawColor(renderer,255,255,255,255);
        SDL_RenderDrawLine(renderer,474,270,486,270);
        SDL_RenderDrawLine(renderer,480,264,480,276);
        const auto target=o.value("target","");
        if(o.at("stage")=="repairing")
            text(300,318,"Repair "+o.at("repair_ticks").dump()+" of "+o.at("repair_duration").dump()+"   Q cancel",true);
        else if(mode=="vehicle")
            text(24,132,std::to_string(std::lround(o.value("speed_mps",0.)*3.6))+" km per hour");
        else if(!target.empty()) {
            auto prompt="E  "+(target=="panel"?"repair":target);
            text((width-int(prompt.size())*6*scale)/2,target=="keeper"?height*7/10:318,prompt,true);
        }
        if(opts.value("subtitles",true)&&!o.value("hint","").empty()) text(24,462,o.at("hint"),true);
        text(24,498,mode=="vehicle"?"WASD drive   Space brake   E exit   Esc menu":
                                     "WASD move   Space jump   E interact   Esc menu");
    }
}
struct Input {
    std::unique_ptr<SDL_GameController,decltype(&SDL_GameControllerClose)> pad{nullptr,SDL_GameControllerClose};
    std::bitset<SDL_NUM_SCANCODES> held, pressed;
    std::bitset<SDL_CONTROLLER_BUTTON_MAX> buttons;
    std::string mode, disconnected;
    size_t selection=0;
    bool focused=true;
    double dx=0,dy=0;
    void clear() {
        held.reset(); pressed.reset(); buttons.reset();
        dx=dy=0;
    }
    bool poll() {
        SDL_Event e;
        while(SDL_PollEvent(&e)) {
            if(e.type==SDL_QUIT) return false;
            if(e.type==SDL_WINDOWEVENT) {
                if(e.window.event==SDL_WINDOWEVENT_CLOSE) return false;
                if(e.window.event==SDL_WINDOWEVENT_FOCUS_LOST) {
                    clear(); focused=false; disconnected="focus_lost";
                }
                if(e.window.event==SDL_WINDOWEVENT_FOCUS_GAINED) focused=true;
            }
            if(e.type==SDL_CONTROLLERDEVICEADDED&&!pad)
                pad.reset(SDL_GameControllerOpen(e.cdevice.which));
            if(e.type==SDL_CONTROLLERDEVICEREMOVED&&pad&&!SDL_GameControllerGetAttached(pad.get())) {
                clear(); pad.reset(); disconnected="device_removed";
            }
            if(!focused) continue;
            if(e.type==SDL_CONTROLLERBUTTONDOWN&&pad&&SDL_GameControllerFromInstanceID(e.cbutton.which)==pad.get())
                buttons.set(e.cbutton.button);
            if(e.type==SDL_KEYDOWN&&!e.key.repeat) {
                held.set(e.key.keysym.scancode); pressed.set(e.key.keysym.scancode);
            }
            if(e.type==SDL_KEYUP) held.reset(e.key.keysym.scancode);
            if(e.type==SDL_MOUSEMOTION&&SDL_GetRelativeMouseMode()) {
                dx+=e.motion.xrel; dy+=e.motion.yrel;
            }
        }
        return true;
    }
    J sample(const J& o) {
        const auto& ui=o.at("ui");
        const auto& opts=ui.at("options");
        if(mode!=ui.at("context").get_ref<const std::string&>()) {
            if(!mode.empty()) clear();
            mode=ui.at("context").get<std::string>();
            selection=0;
        }
        bool menu=o.value("paused",false)||mode=="dialogue";
        if(bool(SDL_GetRelativeMouseMode())!=(focused&&!menu))
            SDL_SetRelativeMouseMode(focused&&!menu?SDL_TRUE:SDL_FALSE);
        J actions=J::array();
        if(!focused) return actions;
        auto key=pressed;
        auto tap=buttons;
        pressed.reset(); buttons.reset();
        auto down=held|key;
        auto choose=[](J id){return J::array({{{"action","ui"},{"value",id}}});};
        bool use=key[SDL_SCANCODE_E]||tap[SDL_CONTROLLER_BUTTON_X];
        bool jump=key[SDL_SCANCODE_SPACE]||tap[SDL_CONTROLLER_BUTTON_A];
        bool cancel=key[SDL_SCANCODE_Q]||tap[SDL_CONTROLLER_BUTTON_B];
        if(key[SDL_SCANCODE_ESCAPE]||tap[SDL_CONTROLLER_BUTTON_START])
            return choose(o.value("paused",false)?"resume":"pause");
        if(menu) {
            const auto& ids=ui.at("buttons");
            auto n=ids.size();
            if(!n) return actions;
            if(key[SDL_SCANCODE_DOWN]||key[SDL_SCANCODE_S]||tap[SDL_CONTROLLER_BUTTON_DPAD_DOWN]) ++selection;
            if(key[SDL_SCANCODE_UP]||key[SDL_SCANCODE_W]||tap[SDL_CONTROLLER_BUTTON_DPAD_UP]) selection+=n-1;
            selection%=n;
            if(cancel) return choose(mode=="dialogue"?"decline":mode=="pause"?"resume":"back");
            if(use||jump||key[SDL_SCANCODE_RETURN]) return choose(ids.at(selection));
            return actions;
        }
        if(key[SDL_SCANCODE_I]) return choose("inventory");
        if(key[SDL_SCANCODE_J]) return choose("quest");
        if(key[SDL_SCANCODE_R]) return choose("retry");
        if(cancel&&o.at("stage")=="repairing") return choose("cancel");
        auto axis=[&](SDL_GameControllerAxis a) {
            double v=pad?SDL_GameControllerGetAxis(pad.get(),a)/32768.:0;
            return std::copysign(std::max(0.,std::abs(v)-.18)/.82,v);
        };
        auto add=[&](const char* name,J value){actions.push_back({{"action",name},{"value",value}});};
        auto look=[&](double v){return std::clamp(v*opts.value("sensitivity",1.),-max_look_rad,max_look_rad);};
        double yaw=look(-dx*.0025-axis(SDL_CONTROLLER_AXIS_RIGHTX)*.055+
                        (down[SDL_SCANCODE_LEFT]-down[SDL_SCANCODE_RIGHT])*.04);
        double pitch=look((-dy*.0025-axis(SDL_CONTROLLER_AXIS_RIGHTY)*.045)*(opts.value("invert",false)?-1:1));
        dx=dy=0;
        double x=down[SDL_SCANCODE_D]-down[SDL_SCANCODE_A]+axis(SDL_CONTROLLER_AXIS_LEFTX);
        double y=down[SDL_SCANCODE_W]-down[SDL_SCANCODE_S]-axis(SDL_CONTROLLER_AXIS_LEFTY);
        if(mode=="vehicle") {
            add("drive",std::clamp(y+axis(SDL_CONTROLLER_AXIS_TRIGGERRIGHT)-axis(SDL_CONTROLLER_AXIS_TRIGGERLEFT),-1.,1.));
            add("steer",std::clamp(-x,-1.,1.));
            add("brake",down[SDL_SCANCODE_SPACE]||jump||(pad&&SDL_GameControllerGetButton(pad.get(),SDL_CONTROLLER_BUTTON_A))?1.:0.);
        } else {
            double norm=std::max(1.,std::hypot(x,y));
            if(x||y) add("move",{x/norm,y/norm});
            if(jump) add("jump",true);
        }
        if(yaw||pitch) add("look",{yaw,pitch});
        if(use) add("interact",true);
        return actions;
    }
};
}

J play_window(J& s,const Path& root,const Path& trace,const Path& replay,const PlayerOptions& options) {
    Runtime runtime;
    PlayerFrame painter(options);
    Input input;
    const auto id=s.at("instance_id").get<std::string>();
    std::unique_ptr<SDL_Window,decltype(&SDL_DestroyWindow)> window(
        SDL_CreateWindow(("B3D Island | "+id).c_str(),SDL_WINDOWPOS_CENTERED,SDL_WINDOWPOS_CENTERED,
                         width,height,SDL_WINDOW_RESIZABLE),SDL_DestroyWindow);
    check(window!=nullptr);
    std::unique_ptr<SDL_Renderer,decltype(&SDL_DestroyRenderer)> renderer(
        SDL_CreateRenderer(window.get(),-1,SDL_RENDERER_SOFTWARE),SDL_DestroyRenderer);
    auto* screen=renderer.get();
    check(screen!=nullptr);
    check(SDL_RenderSetLogicalSize(screen,width,height)==0);
    std::unique_ptr<SDL_Texture,decltype(&SDL_DestroyTexture)> texture(
        SDL_CreateTexture(screen,SDL_PIXELFORMAT_ARGB8888,SDL_TEXTUREACCESS_STREAMING,width,height),SDL_DestroyTexture);
    check(texture!=nullptr);
    std::vector<uint32_t> pixels(width*height);
    // Compose in logical pixels before scaling to the desktop. The captured
    // image then includes exactly the HUD shown, even on a resized window.
    std::unique_ptr<SDL_Surface,decltype(&SDL_FreeSurface)> surface(
        SDL_CreateRGBSurfaceWithFormatFrom(pixels.data(),width,height,32,width*sizeof(uint32_t),
                                           SDL_PIXELFORMAT_ARGB8888),SDL_FreeSurface);
    check(surface!=nullptr);
    std::unique_ptr<SDL_Renderer,decltype(&SDL_DestroyRenderer)> overlay(
        SDL_CreateSoftwareRenderer(surface.get()),SDL_DestroyRenderer);
    check(overlay!=nullptr);
    check(SDL_SetRenderDrawBlendMode(overlay.get(),SDL_BLENDMODE_BLEND)==0);
    Trace file(s,trace,replay);
    Speaker speaker;
    std::optional<audio::Island> sound;
    auto reset_audio=[&] {
        sound.emplace(false);
        if(speaker.device) {
            SDL_ClearQueuedAudio(speaker.device);
            sound->set_output([&](std::span<const float> block){return speaker.queue(block);});
        }
    };
    reset_audio();
    J content=s.value("content",J::object());
    std::string loaded;
    using Clock=std::chrono::steady_clock;
    auto then=Clock::now();
    timing::FixedRate60 pacing(then);
    const bool standalone=root.empty()&&replay.empty();
    std::string notice;
    auto notice_until=then;
    double due=1;
    Tick frames=0;
    while(!file.eof()&&input.poll()) {
        auto now=Clock::now();
        due=std::min(6.,due+std::chrono::duration<double>(now-then).count()*60);
        then=now;
        if(due<1) { pacing.wait_remaining(now,1-due); continue; }
        if(standalone&&(input.pressed[SDL_SCANCODE_F5]||input.pressed[SDL_SCANCODE_F9])) {
            bool save=input.pressed[SDL_SCANCODE_F5];
            input.clear();
            try {
                if(save) {
                    quick_save(s);
                    notice="Game saved";
                } else if(!trace.empty()) {
                    notice="Load unavailable during recording";
                } else {
                    quick_load(s);
                    content=s.value("content",J::object());
                    SDL_SetWindowTitle(window.get(),("B3D Island | "+s.at("instance_id").get<std::string>()).c_str());
                    input.mode.clear();
                    input.selection=0;
                    reset_audio();
                    notice="Game loaded";
                }
            } catch(const Error& e) {
                notice=(save?"Save failed  ":"Load failed  ")+e.code;
            } catch(const std::exception&) {
                notice=save?"Save failed":"Load failed";
            }
            notice_until=now+std::chrono::seconds(3);
            due=0;
        }
        {
            std::unique_ptr<FileLock> lock;
            if(!root.empty()) {
                lock=std::make_unique<FileLock>(session_file(root,id).string()+".lock");
                s=read_session(root,id);
                if(s.at("stopped")==true) break;
            }
            bool dirty=false;
            while(due>=1&&!file.eof()) {
                --due;
                if(!replay.empty()) {
                    if(!file.advance(s,J::array())) break;
                } else {
                    if(s.value("manual",false)) continue;
                    auto controller=s.value("controls",J::object()).value("controller","device");
                    if(controller=="cli") {
                        input.clear();
                        scheduled_tick(s);
                    } else if(controller=="device") {
                        if(!input.disconnected.empty()) {
                            release(s,input.disconnected);
                            input.disconnected.clear();
                        }
                        if(!file.advance(s,input.sample(observe(s)))) break;
                    } else continue;
                }
#ifdef B3D_HAS_WORLD
                if(s.contains("stream_instance_id")) world::follow(root,s);
#endif
                sound->step(s,s.at("events"));
                dirty=true;
            }
            if(!root.empty()&&dirty) {
                s["audio"]["inspect"]=sound->inspect();
                write_session(root,s);
            }
        }
        if(!root.empty()&&s.at("manifest_digest")!=loaded) {
            loaded=s.at("manifest_digest").get<std::string>();
            content=loaded=="builtin"?J::object():assets::load(root,loaded);
        }
        auto scene=island_scene(s);
        if(!content.empty()) merge_island_asset(scene,s,content);
        painter.draw(pixels.data(),width,height,scene,s);
        hud(overlay.get(),observe(s),input.selection,now<notice_until?notice:
            standalone&&s.value("paused",false)?(trace.empty()?"F5 save   F9 load":"F5 save"):"");
        SDL_RenderPresent(overlay.get());
        if(painter.wants_capture()) painter.capture(pixels.data(),width,height,s);
        check(SDL_UpdateTexture(texture.get(),nullptr,pixels.data(),width*sizeof(uint32_t))==0);
        SDL_SetRenderDrawColor(screen,0,0,0,255);
        check(SDL_RenderClear(screen)==0);
        check(SDL_RenderCopy(screen,texture.get(),nullptr,nullptr)==0);
        SDL_RenderPresent(screen);
        ++frames;
        if(painter.complete()&&replay.empty()) break;
    }
    file.finish();
    if(!root.empty()) {
        FileLock lock(session_file(root,id).string()+".lock");
        s=read_session(root,id);
        release(s,"closed");
        s["stopped"]=true;
        write_session(root,s);
    }
    return {{"tick",s.at("tick")},{"observation",observe(s)},{"digest",digest(s)},{"replayed",!replay.empty()},
            {"backend","sdl2"},{"renderer",painter.report()},
            {"driver",SDL_GetCurrentVideoDriver()},{"frames",frames},{"audio",sound->inspect()}};
}
}
