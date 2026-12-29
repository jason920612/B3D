#pragma once
#include "session.hpp"
#include "physics/world.hpp"

namespace b3d::play {
physics::Bodies island_bodies(const J& session, bool include_car = true);
J island_walls(const J& session);
J island_scene(const J& session);
const J& island_content();
J dock_camera(const J& session);
J island_lights(const J& asset);
physics::V door_center(const J& session,const char* id);
void bind_island_asset(J& session,const J& asset);
void merge_island_asset(J& scene,const J& session,const J& asset);
}
