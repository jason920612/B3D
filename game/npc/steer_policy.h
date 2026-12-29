#pragma once
#include <stdint.h>

/* b3d.npc.steer.score/1. Only viable host samples cross this boundary.
   Distances in metres. An empty neighbourhood has minimum_gap_m = 0.
   Return a finite non-negative cost < 1e20. No retained state or callbacks. */
typedef struct {
    double deviation_mps;
    double minimum_gap_m;
    double inverse_gap_sum;
    uint32_t neighbors;
    uint32_t reserved;
} B3DSteerSample;

typedef struct {
    uint32_t abi, state_version, platform, license, same_build_replay;
} B3DSteerPolicy;

enum { B3D_STEER_WINDOWS_X64=1, B3D_STEER_LINUX_X64=2, B3D_STEER_PROJECT=1 };

#ifdef __cplusplus
extern "C" {
#endif
B3DSteerPolicy b3d_clearance_policy(void);
double b3d_clearance_score(B3DSteerSample sample);
#ifdef __cplusplus
}
#endif
