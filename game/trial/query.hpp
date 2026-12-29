#pragma once
#include <algorithm>
#include <vector>
namespace bench {
// Equal-width walls in one partition, all moving with that partition.
// Return first continuous time of impact in [0,1], or -1 if unloaded or missed.
inline double query(const std::vector<double>& walls, double x, double delta, double velocity, bool loaded) {
    if (!loaded) return -1;
    const double speed = delta - velocity;
    double first = 2;
    for (double left : walls) {
        const double right = left + 0.125;
        if (x >= left && x <= right) return 0;
        if (speed == 0) continue;
        const double t = ((speed > 0 ? left : right) - x) / speed;
        if (t >= 0 && t <= 1) first = std::min(first, t);
    }
    return first > 1 ? -1 : first;
}
}
