#pragma once
#include "src/api.hpp"
#include <memory>
#include <span>

namespace b3d::audio {
class Island {
    struct Impl;
    std::unique_ptr<Impl> impl;
public:
    explicit Island(bool physical = false);
    ~Island();
    // Before the first step, optionally install a non-blocking sink. The view
    // contains 800 interleaved stereo frames at 48 kHz, valid during this call.
    void set_output(std::function<bool(std::span<const float>)> write);
    void step(const J& session, const J& events);
    J inspect() const;
};
J operation(const Path& root, const J& request);
}
