#pragma once
#include "api.hpp"

namespace b3d::play {
// The caller owns one serializable policy per player. Only pass public observations.
// Check done/failed before scheduling the returned actions for the next tick.
J bot_actions(J& bot, const J& observation);
}
