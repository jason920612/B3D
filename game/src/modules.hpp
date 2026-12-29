#pragma once

#include "api.hpp"
#include <memory>

namespace b3d {
// A lease pins a verified DLL and identifies the module generation it can use.
// Only the caller holding the instance write lock may commit a step.
struct ModuleImage;
using ModuleLease = std::shared_ptr<const ModuleImage>;
ModuleLease borrow_module(const J& lock);
void validate_module(const J& lock);
std::int64_t checked_step(const ModuleLease& lease, const J& current_lock,
                          std::int64_t value, std::int64_t add);
}
