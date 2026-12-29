#include "host.hpp"
extern "C" int32_t B3D_GAME_CALL b3d_game_query_v1(const B3DGameHost*, B3DGameApi*) noexcept;
int main() {
    B3DGameApi api{};
    if (b3d::sdk::query_counter(b3d_game_query_v1, api)) return 1;
    b3d::sdk::CounterSession session(api, 1);
    int64_t value{}, saved{};
    return session.start(40) || session.step(1, value) || session.finish(saved) ||
           value != 42 || saved != value;
}
