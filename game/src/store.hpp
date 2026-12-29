#pragma once
#include "api.hpp"

namespace b3d {
// Including the current committed step. A restored instance has its own window.
inline constexpr Tick default_history_limit = 4096;
Tick earliest_tick(const J& state);

// A06 fault point after block verification and before manifest publication.
J save_snapshot(const Path& root, const J& state, bool interrupt_before_publish);
} // namespace b3d
