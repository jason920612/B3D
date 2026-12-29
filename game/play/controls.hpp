#pragma once
#include "session.hpp"

namespace b3d::play {
inline constexpr Tick input_window = 120;
inline constexpr double max_look_rad = .35;
void release(J& session, std::string reason);
// True when the UI consumed this snapshot and the world clock must remain frozen.
bool handle_menu(J& session, const J& actions);
}
