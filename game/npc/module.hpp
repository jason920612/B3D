#pragma once
#include "src/api.hpp"
namespace b3d::npc {
bool handles(std::string_view operation);
J operation(const Path& root,const J& request);
void init_session(J& session,const J& parameters);
void step_session(J& session);
void advance_session(J& session,Tick end,J& event_log);
J compile_graph(const J& parameters);
void decide(const J& state,J& actor,Tick tick);
}
