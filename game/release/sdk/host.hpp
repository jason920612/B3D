#pragma once
#include "abi.hpp"

// The caller retains the module image until all sessions have been destroyed.
namespace b3d::sdk {
int32_t query_counter(B3DGameQuery query, B3DGameApi& api) noexcept;
class CounterSession {
    B3DGameApi api_;
    void* handle_{};
    uint64_t generation_;
public:
    CounterSession(const B3DGameApi& api, uint64_t generation) noexcept;
    CounterSession(const CounterSession&) = delete;
    CounterSession& operator=(const CounterSession&) = delete;
    ~CounterSession();
    int32_t start(int64_t initial) noexcept;
    int32_t step(int64_t add, int64_t& result) noexcept;
    int32_t finish(int64_t& saved) noexcept;
};
}
