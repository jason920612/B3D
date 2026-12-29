#include "host.hpp"

namespace b3d::sdk {
int32_t query_counter(B3DGameQuery query, B3DGameApi& api) noexcept {
    api = {};
    const B3DGameHost host{};
    if (!query || query(&host, &api) != B3D_OK ||
        api.size < sizeof(api) || api.major != host.major ||
        api.state_schema != 1 || !(api.features & host.features & B3D_COUNTER_FEATURE) ||
        !api.create || !api.register_system || !api.load || !api.activate ||
        !api.step || !api.stop || !api.drain || !api.save ||
        !api.unregister_system || !api.destroy) return B3D_ABI_MISMATCH;
    return B3D_OK;
}

CounterSession::CounterSession(const B3DGameApi& api, uint64_t generation) noexcept
    : api_(api), generation_(generation) {}
CounterSession::~CounterSession() {
    if (handle_) api_.destroy(handle_);
}
int32_t CounterSession::start(int64_t initial) noexcept {
    if (handle_) return B3D_INVALID_PHASE;
    auto rc = api_.create(generation_, &handle_);
    if (!rc && !handle_) return B3D_INVALID_ARGUMENT;
    if (!rc) rc = api_.register_system(handle_);
    if (!rc) rc = api_.load(handle_, api_.state_schema, initial);
    if (!rc) rc = api_.activate(handle_);
    return rc;
}
int32_t CounterSession::step(int64_t add, int64_t& result) noexcept {
    return handle_ ? api_.step(handle_, generation_, add, &result) : B3D_INVALID_PHASE;
}
int32_t CounterSession::finish(int64_t& saved) noexcept {
    if (!handle_) return B3D_INVALID_PHASE;
    auto rc = api_.stop(handle_);
    if (!rc) rc = api_.drain(handle_);
    uint32_t schema{};
    if (!rc) rc = api_.save(handle_, &schema, &saved);
    if (!rc && schema != api_.state_schema) rc = B3D_INVALID_SCHEMA;
    if (!rc) rc = api_.unregister_system(handle_);
    return rc;
}
}
