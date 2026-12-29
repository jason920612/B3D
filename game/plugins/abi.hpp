#pragma once

#include <stdint.h>
#include <stddef.h>

#if defined(_WIN64) && defined(_M_X64)
#define B3D_GAME_CALL __cdecl
#define B3D_GAME_EXPORT __declspec(dllexport)
inline constexpr uint32_t B3D_GAME_PLATFORM = 1; // Windows
inline constexpr uint32_t B3D_GAME_CONVENTION = 1; // Win64
#elif defined(__linux__) && defined(__x86_64__)
#define B3D_GAME_CALL
#define B3D_GAME_EXPORT __attribute__((visibility("default")))
inline constexpr uint32_t B3D_GAME_PLATFORM = 2; // Linux
inline constexpr uint32_t B3D_GAME_CONVENTION = 2; // System V AMD64
#else
#error "B3D Game modules require Windows x64 or Linux x64."
#endif

// Platform C ABI. No C++ objects, exceptions or heap ownership cross the boundary.
// One exclusive host lease per handle. Calls are synchronous and non-reentrant.
// Input/output pointers are borrowed for the call. destroy releases a handle
// created by this module, including partially prepared candidates on failure.
enum B3DGameStatus : int32_t {
    B3D_OK = 0,
    B3D_INVALID_ARGUMENT = 1,
    B3D_ABI_MISMATCH = 2,
    B3D_INVALID_PHASE = 3,
    B3D_INVALID_SCHEMA = 4,
    B3D_STALE_GENERATION = 5,
    B3D_OVERFLOW = 6,
    B3D_NO_MEMORY = 7
};

inline constexpr uint32_t B3D_GAME_MAJOR = 1;
inline constexpr uint32_t B3D_GAME_MINOR = 0;
inline constexpr uint64_t B3D_COUNTER_FEATURE = 1;

struct alignas(8) B3DGameHost {
    uint32_t size = sizeof(B3DGameHost);
    uint32_t major = B3D_GAME_MAJOR;
    uint32_t minor = B3D_GAME_MINOR;
    uint32_t platform = B3D_GAME_PLATFORM;
    uint32_t architecture = 1; // x86-64
    uint32_t endian = 1;       // little
    uint32_t convention = B3D_GAME_CONVENTION;
    uint32_t allocator = 1;    // module owns all allocations
    uint64_t features = B3D_COUNTER_FEATURE;
};

struct alignas(8) B3DGameApi {
    uint32_t size = sizeof(B3DGameApi); // caller capacity, then bytes returned
    uint32_t major = 0;
    uint32_t minor = 0;
    uint32_t variant = 0;
    uint32_t state_schema = 0;
    uint32_t reserved = 0;
    uint64_t features = 0;
    int32_t (B3D_GAME_CALL *create)(uint64_t, void**) noexcept = nullptr;
    int32_t (B3D_GAME_CALL *register_system)(void*) noexcept = nullptr;
    int32_t (B3D_GAME_CALL *load)(void*, uint32_t, int64_t) noexcept = nullptr;
    int32_t (B3D_GAME_CALL *activate)(void*) noexcept = nullptr;
    int32_t (B3D_GAME_CALL *step)(void*, uint64_t, int64_t, int64_t*) noexcept = nullptr;
    int32_t (B3D_GAME_CALL *stop)(void*) noexcept = nullptr;
    int32_t (B3D_GAME_CALL *drain)(void*) noexcept = nullptr;
    int32_t (B3D_GAME_CALL *save)(void*, uint32_t*, int64_t*) noexcept = nullptr;
    int32_t (B3D_GAME_CALL *unregister_system)(void*) noexcept = nullptr;
    int32_t (B3D_GAME_CALL *destroy)(void*) noexcept = nullptr;
};

using B3DGameQuery = int32_t (B3D_GAME_CALL *)(const B3DGameHost*, B3DGameApi*) noexcept;
static_assert(sizeof(B3DGameHost) == 40 && offsetof(B3DGameHost, features) == 32);
static_assert(sizeof(B3DGameApi) == 112 && offsetof(B3DGameApi, create) == 32);
