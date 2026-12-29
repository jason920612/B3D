#pragma once
#include "session.hpp"
namespace b3d::play {
bool handles(std::string_view operation);
J operation(const Path& root,const J& request);
Path session_file(const Path& root,const std::string& instance);
void write_session(const Path& root,const J& session);
void window_launch(const Path& root,const std::string& instance,const std::string& backend);
struct PlayerOptions;
J play_window(J& session,const Path& root,const Path& trace,const Path& replay,const PlayerOptions& options);
}
