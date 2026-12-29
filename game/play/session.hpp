#pragma once
#include "api.hpp"
namespace b3d::play {
// session = {instance_id,world_id,scenario_id,manifest_digest,seed,tick,mode,
// player_id:"p1",position_m:[x,y,z],yaw_rad:0,pitch_rad:0,grounded:true,
// driving:false,speed_mps:0,stage:"available",fuses:0,rewards:0,beacon:false,
// weather:"clear",dialogue:false,repair_ticks:0,paused:false,graph:{},events:[]}
// +X forward, +Y left, +Z up, yaw positive CCW. events are current tick only
// {event_id,tick,player_id,type,target,result,reason}. actions is protocol array [{action,value}]
// quest.hpp (quest team) initializes gameplay fields, game loop sets tick and clears events BEFORE quest_step
void quest_init(J& session, const J& parameters);
void quest_step(J& session,const J& actions);
J quest_observe(const J& session); // public fields above except graph, plus navigation/targets/hints
// controls.hpp (controls team); caller string from host
J bind_player(J& session,const J& parameters,const std::string& caller);
J submit_input(J& session,const J& parameters,const std::string& caller);
J take_actions(J& session); // called after increment of tick, returns actions array
J ui_tree(const J& observation);
// bot.hpp (bot team) bot state starts {}, set done:true or failed:true and reason
J bot_actions(J& bot,const J& observation);
// session.cpp
J create_session(const J& parameters);
void prepare_dock(J& session,const J& options);
J observe(const J& session);
void tick(J& session,const J& actions); // direct local controls or replay
J run_bot(J& session,Tick budget,bool trace=false);
J read_session(const Path& root,const std::string& instance);
}
