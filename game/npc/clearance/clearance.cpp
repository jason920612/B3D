#include "../steer_policy.h"

B3DSteerPolicy b3d_clearance_policy(void) {
#if defined(_WIN64) && defined(_M_X64)
    return {1,1,B3D_STEER_WINDOWS_X64,B3D_STEER_PROJECT,1};
#elif defined(__linux__) && defined(__x86_64__)
    return {1,1,B3D_STEER_LINUX_X64,B3D_STEER_PROJECT,1};
#else
    return {};
#endif
}

double b3d_clearance_score(B3DSteerSample sample) {
    // The closest obstacle matters more than distant crowd density.
    double shortfall = sample.neighbors && sample.minimum_gap_m<.6 ? .6-sample.minimum_gap_m : 0.;
    return sample.deviation_mps + 10.*shortfall*shortfall + .02*sample.inverse_gap_sum;
}
