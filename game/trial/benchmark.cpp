#include "query.hpp"
#include <chrono>
#include <iomanip>
#include <iostream>
#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#include <psapi.h>
#else
#include <sys/resource.h>
#endif

static auto peak_bytes() {
#ifdef _WIN32
    PROCESS_MEMORY_COUNTERS pm{};
    if (!GetProcessMemoryInfo(GetCurrentProcess(), &pm, sizeof(pm))) return size_t{0};
    return pm.PeakWorkingSetSize;
#else
    rusage ru{};
    getrusage(RUSAGE_SELF, &ru);
    return ru.ru_maxrss * 1024;
#endif
}
int main() {
    std::vector<double> walls;
    for (int i=0;i<4096;++i) walls.push_back(2.0*i);
    std::cout << std::setprecision(17);
    double x, delta, velocity;
    bool loaded;
    using clock = std::chrono::steady_clock;
    while (std::cin >> x >> delta >> velocity >> loaded) {
        auto start = clock::now();
        double result = bench::query(walls,x,delta,velocity,loaded);
        auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(clock::now()-start).count();
        std::cout << result << " " << ns << '\n';
    }
    std::cout << peak_bytes() << '\n';
}
