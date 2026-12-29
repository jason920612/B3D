#include "abi.hpp"

#include <new>

#if !defined(B3D_COUNTER_VARIANT)
#error "M06 requires an explicit counter variant."
#endif

namespace {
constexpr uint32_t variant = B3D_COUNTER_VARIANT;
static_assert(variant <= 2);
constexpr uint32_t schema = 1;

// No background jobs, no callbacks. An exclusive handle lease is sufficient
// to drain this implementation when the last synchronous step returns.
enum class Phase { created, registered, loaded, active, stopped, drained, released };
struct Counter {
    uint64_t generation;
    int64_t value = 0;
    Phase phase = Phase::created;
};

int32_t B3D_GAME_CALL create(uint64_t generation, void** out) noexcept {
    if (!out) return B3D_INVALID_ARGUMENT;
    *out = new (std::nothrow) Counter{generation};
    return *out ? B3D_OK : B3D_NO_MEMORY;
}

template<Phase from, Phase to>
int32_t B3D_GAME_CALL transition(void* handle) noexcept {
    auto* counter = static_cast<Counter*>(handle);
    if (!counter) return B3D_INVALID_ARGUMENT;
    if (counter->phase != from) return B3D_INVALID_PHASE;
    counter->phase = to;
    return B3D_OK;
}

int32_t B3D_GAME_CALL load(void* handle, uint32_t format, int64_t value) noexcept {
    if (format != schema) return B3D_INVALID_SCHEMA;
    const auto status = transition<Phase::registered, Phase::loaded>(handle);
    if (status == B3D_OK) static_cast<Counter*>(handle)->value = value;
    return status;
}

int32_t B3D_GAME_CALL step(void* handle, uint64_t generation, int64_t add, int64_t* out) noexcept {
    auto* counter = static_cast<Counter*>(handle);
    if (!counter || !out) return B3D_INVALID_ARGUMENT;
    if (generation != counter->generation) return B3D_STALE_GENERATION;
    if (counter->phase != Phase::active) return B3D_INVALID_PHASE;

    // Evaluate value + add + variant without overflowing intermediates when
    // the final result is representable, even if add == INT64_MIN.
    int64_t value = counter->value;
    constexpr int64_t delta = variant;
    if (add < 0) {
        add += delta;
    } else {
        if (value > INT64_MAX - delta) return B3D_OVERFLOW;
        value += delta;
    }
    if ((add > 0 && value > INT64_MAX - add) ||
        (add < 0 && value < INT64_MIN - add)) return B3D_OVERFLOW;
    *out = counter->value = value + add;
    return B3D_OK;
}

int32_t B3D_GAME_CALL save(void* handle, uint32_t* format, int64_t* out) noexcept {
    const auto* counter = static_cast<const Counter*>(handle);
    if (!counter || !format || !out) return B3D_INVALID_ARGUMENT;
    if (counter->phase != Phase::drained) return B3D_INVALID_PHASE;
    *format = schema;
    *out = counter->value;
    return B3D_OK;
}

int32_t B3D_GAME_CALL destroy(void* handle) noexcept {
    if (!handle) return B3D_INVALID_ARGUMENT;
    delete static_cast<Counter*>(handle);
    return B3D_OK;
}
} // namespace

extern "C" B3D_GAME_EXPORT int32_t B3D_GAME_CALL
b3d_game_query_v1(const B3DGameHost* host, B3DGameApi* out) noexcept {
    if (!host || !out) return B3D_INVALID_ARGUMENT;
    constexpr B3DGameHost supported{};
    if (host->size < sizeof(B3DGameHost) || out->size < sizeof(B3DGameApi) ||
        host->major != supported.major || host->platform != supported.platform ||
        host->architecture != supported.architecture || host->endian != supported.endian ||
        host->convention != supported.convention || host->allocator != supported.allocator ||
        !(host->features & B3D_COUNTER_FEATURE)) return B3D_ABI_MISMATCH;

    B3DGameApi api{};
    api.major = variant == 0 ? 2 : B3D_GAME_MAJOR; // negative ABI fixture
    api.minor = B3D_GAME_MINOR;
    api.variant = variant;
    api.state_schema = schema;
    api.features = host->features & B3D_COUNTER_FEATURE;
    api.create = create;
    api.register_system = transition<Phase::created, Phase::registered>;
    api.load = load;
    api.activate = transition<Phase::loaded, Phase::active>;
    api.step = step;
    api.stop = transition<Phase::active, Phase::stopped>;
    api.drain = transition<Phase::stopped, Phase::drained>;
    api.save = save;
    api.unregister_system = transition<Phase::drained, Phase::released>;
    api.destroy = destroy;
    *out = api;
    return B3D_OK;
}
