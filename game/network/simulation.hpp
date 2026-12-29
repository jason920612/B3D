#pragma once
#include "src/api.hpp"

namespace b3d::network {
void init_sim(J& world,const J& parameters);
void add_player(J& world,const std::string& player);
J arrival(const J& world,const J& index,const std::string& tx,const J& reserved);
void remove_player(J& world,const std::string& player);
void validate_actions(const J& actions);
// 呼叫者先推進 tick。只有權威世界寫入區域接觸、角色進度及物品歸屬。
J step_sim(J& world,const J& actions,bool bodies=true);
void step_bodies(J& physics);
J visible(const J& world,const std::string& player,bool include_bodies=true);
J common_bodies(const J& world);
bool common_visibility(const J& world,const J& public_view);
void add_private_fields(J& item,const J& world,const std::string& player);
}
