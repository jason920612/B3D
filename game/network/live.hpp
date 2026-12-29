#pragma once
#include "src/api.hpp"
#include <memory>
#include <functional>
#include <map>

namespace b3d::network {
#ifdef B3D_HAS_PHYSICS
J platform_world(Tick seed);
void platform_step(J& world,const J& input);
J historical_shot(const std::map<Tick,J>& history,Tick now,Tick confirmed,Tick one_way,Tick max_age);
#endif
namespace live {
void initialize(J& w);
void advance(J& w,const J& actions);
void project(const J& w,J& view);
struct Channel;
using Handle=std::shared_ptr<Channel>;
using Transmit=std::function<void(Tick,const std::string&)>;
using Receive=std::function<std::string(Tick)>;
// begin/capture/commit run only under the authority lock. Discard the stage
// on rollback. The transport never waits for the socket under that lock.
void begin();
void capture(const J& w);
void commit(const J& db);
Handle open(const J& params,const J& item);
bool streaming(const std::string& id);
J shot(const J& w,const std::string& id,Tick tick);
void send(Handle h,const Transmit& write,const Receive& read);
void receive(J& item,const J& p,const Receive& read,const Transmit& write);
}
}
