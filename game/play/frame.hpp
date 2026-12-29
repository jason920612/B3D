#pragma once
#include "session.hpp"
#include <memory>

namespace b3d::play {
struct PlayerOptions {
    std::string backend="auto";
    std::string sun_shadows="off";
#ifdef B3D_PLAYER_D3D12
    static constexpr bool dxr_compiled=true;
#else
    static constexpr bool dxr_compiled=false;
#endif
    Path capture_path;
    Path dock_record;
    Tick record_through=600;
    std::string dock_view="player";
    Tick capture_tick=0;
    bool stop_after_capture=false;
    Tick frame_limit=0;
};
J player_backends();
class PlayerFrame {
    struct State;
    std::unique_ptr<State> state;
public:
    explicit PlayerFrame(const PlayerOptions& options);
    ~PlayerFrame();
    void draw(uint32_t* pixels,int width,int height,const J& scene,const J& session);
    bool wants_capture() const;
    void capture(const uint32_t* pixels,int width,int height,const J& session);
    bool complete() const;
    J report() const;
};
}
