#include <cmath>
#include <cstdint>

namespace {
constexpr double bend_gain = 0.5;
constexpr double tau = 6.283185307179586476925286766559;
}

// Interleaved XYZ coordinates and counterclockwise quads, in caller-owned buffers.
extern "C" __declspec(dllexport) int b3d_road_v1(
    double width, double length, std::uint32_t segments, double bend,
    double* xyz, std::uint32_t xyz_count,
    std::uint32_t* quads, std::uint32_t index_count, double* gain) noexcept
{
    if (!std::isfinite(width) || !std::isfinite(length) || !std::isfinite(bend) ||
        width < 0.001 || width > 100000 || length < 0.001 || length > 100000 ||
        std::abs(bend) > 100000 || segments < 1 || segments > 65536 ||
        !std::isfinite(bend_gain)) {
        return 1;
    }
    if (!xyz || !quads || !gain || xyz_count != 6 * (segments + 1) ||
        index_count != 4 * segments) {
        return 2;
    }
    *gain = bend_gain;
    for (std::uint32_t i = 0; i <= segments; ++i) {
        const double t = static_cast<double>(i) / segments;
        const double shift = i == segments ? 0.0 : bend * std::sin(tau * t) * bend_gain;
        const double left = shift - width / 2;
        const double right = shift + width / 2;
        if (!std::isfinite(shift) || static_cast<float>(left) >= static_cast<float>(right)) {
            return 3;
        }
        double* row = xyz + 6 * i;
        row[0] = left;
        row[3] = right;
        row[1] = row[4] = length * t;
        row[2] = row[5] = 0.0;
        if (i < segments) {
            std::uint32_t* face = quads + 4 * i;
            face[0] = 2 * i;
            face[1] = 2 * i + 1;
            face[2] = 2 * i + 3;
            face[3] = 2 * i + 2;
        }
    }
    return 0;
}
