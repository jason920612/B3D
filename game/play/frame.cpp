#include "frame.hpp"
#include "raster.hpp"
#include "island.hpp"
#include "src/platform.hpp"
#ifdef B3D_PLAYER_GPU
#include "render/player.hpp"
#endif
#include <chrono>
#include <cstring>

namespace b3d::play {
J player_backends() {
    J list=J::array({"auto"});
#ifdef B3D_PLAYER_D3D12
    list.push_back("d3d12");
#endif
#ifdef B3D_PLAYER_VULKAN
    list.push_back("vulkan");
#endif
    list.push_back("software");
    return list;
}
struct PlayerFrame::State {
    PlayerOptions options;
    std::string active;
    bool dxr=false, dock_active=false;
    J shadow_reason=nullptr;
    J diagnostics=J::array(), capture_info=nullptr;
    Tick frames=0, secondary_frames=0, recorded=0, tick=0, next_record=0;
    bool recorded_end=false;
    bool wants_record() const {
        return !options.dock_record.empty()&&!recorded_end&&
               (tick==options.record_through||(tick<options.record_through&&tick>=next_record));
    }
    std::vector<uint32_t> inset;
    double draw_ms=0;
#ifdef B3D_PLAYER_GPU
    std::unique_ptr<render::PlayerGPU> gpu;
    void shadow_failure(const Error& e,const char* reason) {
        diagnostics.push_back({{"backend","d3d12"},{"sun_shadows","dxr"},{"code",e.code},
                               {"message",e.what()},{"details",e.details}});
        shadow_reason=reason;
        dxr=false;
    }
#endif
    void choose() {
        auto candidates=player_backends();
        for(auto& name:candidates) {
            auto backend=name.get<std::string>();
            if(backend=="auto"||(options.backend!="auto"&&options.backend!=backend)) continue;
            if(options.sun_shadows=="dxr"&&backend!="d3d12") continue;
            if(backend=="software") {active=backend;return;}
#ifdef B3D_PLAYER_GPU
            if(backend=="d3d12"&&options.sun_shadows!="off"&&shadow_reason.is_null()) {
                try {
                    gpu=std::make_unique<render::PlayerGPU>(backend,exe_path().parent_path()/"shaders",std::string{},true);
                    dxr=true;
                    active=backend;
                    return;
                } catch(const Error& e) {
                    if(options.sun_shadows=="dxr") throw;
                    shadow_failure(e,"dxr_initialization_failed");
                }
            }
            try {
                gpu=std::make_unique<render::PlayerGPU>(backend,exe_path().parent_path()/"shaders");
                active=backend;
                return;
            } catch(const Error& e) {
                if(options.backend!="auto") throw;
                diagnostics.push_back({{"backend",backend},{"code",e.code},{"message",e.what()}});
            }
#endif
        }
        throw Error("CAPABILITY_UNAVAILABLE","Requested player backend unavailable",
                    {{"requested",options.backend},{"compiled",candidates}});
    }
};
PlayerFrame::PlayerFrame(const PlayerOptions& options):state(std::make_unique<State>()) {
    state->options=options;
    if(!options.dock_record.empty()) {
        const auto parent=options.dock_record.parent_path();
        if(std::filesystem::exists(options.dock_record))
            throw Error("REVISION_CONFLICT","Choose a new recording directory");
        if(!std::filesystem::is_directory(parent))
            throw Error("NOT_FOUND","Choose an existing parent directory for the recording");
        // Windows and SDL render at 960 x 540. Reserve a small allowance per BMP plus directory space.
        const auto needed=(2+options.record_through/4)*(54ull+960*540*4+4096)+4*1024*1024;
        const auto available=std::filesystem::space(parent).available;
        if(available==std::uintmax_t(-1)||available<needed)
            throw Error("RESOURCE_EXHAUSTED","Insufficient space for dock recording",
                        {{"required_bytes",needed},{"available_bytes",available}});
    }
    if(!options.capture_path.empty()) {
        if(options.capture_path.extension()!=".bmp") throw Error("INVALID_ARGUMENT","Capture expects a .bmp path");
        if(file_exists(options.capture_path)) throw Error("REVISION_CONFLICT","Capture destination already exists");
    }
    state->choose();
}
PlayerFrame::~PlayerFrame()=default;
void PlayerFrame::draw(uint32_t* pixels,int w,int h,const J& scene,const J& session) {
    using Clock=std::chrono::steady_clock;
    auto start=Clock::now();
    auto render_view=[&](uint32_t* destination,const J& view) {
#ifdef B3D_PLAYER_GPU
    while(state->gpu) {
        try {state->gpu->draw(destination,w,h,view,session);break;}
        catch(const Error& e) {
            if(state->dxr) {
                if(state->options.sun_shadows=="dxr") throw;
                // 釋放出錯的裝置，在同一幀以原後端順序重試，之後不再啟用 DXR。
                state->shadow_failure(e,"dxr_draw_failed");
                state->gpu.reset();
                state->choose();
                continue;
            }
            if(state->options.backend!="auto") throw;
            state->diagnostics.push_back({{"backend",state->active},{"code",e.code},{"message",e.what()}});
            state->gpu.reset();
            state->active="software";
        }
    }
#endif
    if(state->active=="software") raster(destination,w,h,view,session);
    };
    state->tick=session.at("tick").get<Tick>();
    state->dock_active=session.value("dock_showcase",false);
    const auto& mode=state->options.dock_view;
    if(mode!="side") render_view(pixels,scene);
    if(mode!="player") {
        if(!session.value("dock_showcase",false))
            throw Error("INVALID_ARGUMENT","Dock camera requires a dock session");
        J side=scene;
        side["camera"]=dock_camera(session);
        if(mode=="side") render_view(pixels,side);
        else {
            // The inset uses the same committed simulation step, without advancing it again.
            state->inset.resize(size_t(w)*h);
            render_view(state->inset.data(),side);
            const int iw=w/4,ih=h/4,top=h*14/100,left=w-iw-w/80;
            for(int y=0;y<ih;++y) for(int x=0;x<iw;++x) {
                const bool border=x<2||y<2||x>=iw-2||y>=ih-2;
                // Filter the full side view so a thin guide remains visible across camera motion.
                unsigned red=8,green=8,blue=8;
                for(int j=0;j<4;++j) for(int i=0;i<4;++i) {
                    const auto c=state->inset[(y*4+j)*w+x*4+i];
                    red+=(c>>16)&255u;
                    green+=(c>>8)&255u;
                    blue+=c&255u;
                }
                const auto sample=0xff000000u|((red>>4)<<16)|((green>>4)<<8)|(blue>>4);
                pixels[(top+y)*w+left+x]=border?0xfff5dc91u:sample;
            }
            ++state->secondary_frames;
        }
    }
    state->draw_ms+=std::chrono::duration<double,std::milli>(Clock::now()-start).count();
    ++state->frames;
}
bool PlayerFrame::complete() const {
    return (state->options.frame_limit&&state->frames>=state->options.frame_limit)||
           (state->options.capture_tick&&state->tick>=state->options.capture_tick&&state->options.stop_after_capture);
}
bool PlayerFrame::wants_capture() const {
    return state->wants_record()||
           (!state->options.capture_path.empty()&&state->capture_info.is_null()&&
            state->tick>=state->options.capture_tick&&(!state->options.frame_limit||complete()));
}
void PlayerFrame::capture(const uint32_t* pixels,int w,int h,const J& session) {
    // Uncompressed top-down BGRA bitmap. The final framebuffer includes the local HUD.
    const auto& path=state->options.capture_path;
    if(!wants_capture()) return;
    if(w<=0||h<=0||w>16384||h>16384) throw Error("INVALID_ARGUMENT","Invalid framebuffer dimensions");
    uint32_t bytes=uint32_t(w)*uint32_t(h)*4;
    std::string bmp(54+bytes,'\0');
    auto u32=[&](size_t offset,uint32_t n) {
        for(int i=0;i<4;i++) bmp[offset+i]=static_cast<char>(n>>(8*i));
    };
    bmp[0]='B';bmp[1]='M';u32(2,54+bytes);u32(10,54);u32(14,40);u32(18,w);u32(22,-h);
    bmp[26]=1;bmp[28]=32;u32(34,bytes);
    std::memcpy(bmp.data()+54,pixels,bytes);
    if(state->wants_record()) {
        const auto& dir=state->options.dock_record;
        if(!state->recorded&&!std::filesystem::create_directory(dir))
            throw Error("REVISION_CONFLICT","Recording directory already exists");
        const auto file=dir/(std::to_string(state->tick)+".bmp");
        if(file_exists(file)) throw Error("REVISION_CONFLICT","Recording frame already exists");
        atomic_write(file,bmp);
        ++state->recorded;
        state->recorded_end=state->tick==state->options.record_through;
        state->next_record=4*(state->tick/4+1);
    }
    if(path.empty()||!state->capture_info.is_null()||state->tick<state->options.capture_tick||
       (state->options.frame_limit&&!complete())) return;
    auto guard=path;
    guard+=".lock";
    FileLock lock(guard);
    if(file_exists(path)) throw Error("REVISION_CONFLICT","Capture already exists");
    atomic_write(path,bmp);
    auto u=path.u8string();
    state->capture_info={{"path",std::string(reinterpret_cast<const char*>(u.data()),u.size())},
        {"width",w},{"height",h},{"frame",state->frames},{"tick",session.at("tick")},
        {"backend",state->active},{"hud",true},{"sha256",sha256(bmp)}};
}
J PlayerFrame::report() const {
    J reason=state->shadow_reason;
    if(state->options.sun_shadows=="auto"&&!state->dxr&&reason.is_null())
        reason=PlayerOptions::dxr_compiled?"backend_not_d3d12":"dxr_not_compiled";
    J result={{"requested",state->options.backend},{"backend",state->active},{"frames",state->frames},
              {"sun_shadows",{{"requested",state->options.sun_shadows},{"active",state->dxr?"dxr":"off"},
                              {"reason",reason}}},
              {"draw_ms",state->draw_ms},{"fallbacks",state->diagnostics},{"capture",state->capture_info}};
    if(state->dock_active) {
        result["dock_view"]=state->options.dock_view;
        result["secondary_frames"]=state->secondary_frames;
        result["dock_recorded"]=state->recorded;
        if(!state->options.dock_record.empty()) result["dock_record_through"]=state->options.record_through;
    }
#ifdef B3D_PLAYER_GPU
    if(state->gpu) result["device"]=state->gpu->info();
#endif
    return result;
}
}
