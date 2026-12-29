#pragma once

#include <algorithm>
#include <compare>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <stdexcept>
#include <string>
#include <string_view>
#include <type_traits>
#include <utility>
#include <vector>

namespace b3d {

// 工作只能寫入自己分片的暫存。所有工作結束後，轉送最小失敗索引的例外。
void parallel_for(std::size_t count, std::size_t workers,
                  const std::function<void(std::size_t)>& work);

// 一律由相鄰邏輯分片兩兩合併。奇數項直接晉級，避免補值影響浮點結果。
template<class T, class Merge>
T fixed_reduce(std::vector<T> values, Merge merge, T empty_value) {
    if (values.empty()) return empty_value;
    std::size_t n = values.size();
    while (n > 1) {
        for (std::size_t i = 0; i < n / 2; ++i) {
            values[i] = merge(std::move(values[2 * i]), std::move(values[2 * i + 1]));
        }
        if (n % 2) values[n / 2] = std::move(values[n - 1]);
        n = n / 2 + n % 2;
    }
    return std::move(values.front());
}

template<class T, class Map, class Merge>
T fixed_map_reduce(std::size_t count, std::size_t workers, Map map,
                   Merge merge, T empty_value) {
    static_assert(!std::is_same_v<T, bool>, "use byte flags for independent writes");
    std::vector<T> values(count);
    parallel_for(count, workers, [&](std::size_t i) { values[i] = map(i); });
    return fixed_reduce(std::move(values), std::move(merge), std::move(empty_value));
}

std::uint64_t stream_seed(std::uint64_t seed, std::string_view system,
                          std::size_t shard) noexcept;

enum class Phase { input, intent, physics, post, validate };

struct FieldAccess {
    std::string field;      // 完整欄位 ID，涵蓋元件或非 ECS 資源
    std::string partition;  // 空字串表示全部分區
    std::string merger;     // 非空時，寫入各自的輸出緩衝，由同名合併器消費
};

struct SystemSpec {
    std::string id;
    Phase phase;
    std::vector<FieldAccess> reads;
    std::vector<FieldAccess> writes;
    std::vector<std::string> after;
    std::vector<std::string> before;
    std::size_t shards = 1;
    bool caller_only = false;
};

// 每個分片用獨立序號產出紀錄。同一合併器的紀錄須按此鍵合併，禁止重複。
struct OutputKey {
    std::string system;
    std::size_t shard;
    std::string entity;
    std::uint64_t sequence;
    auto operator<=>(const OutputKey&) const = default;
};

template<class T>
void order_outputs(std::vector<std::pair<OutputKey, T>>& outputs) {
    std::ranges::sort(outputs, {}, &std::pair<OutputKey, T>::first);
    for (std::size_t i = 1; i < outputs.size(); ++i)
        if (outputs[i - 1].first == outputs[i].first)
            throw std::invalid_argument("duplicate output: " + outputs[i].first.system);
}

class Schedule {
public:
    explicit Schedule(std::vector<SystemSpec> systems);
    using Work = std::function<void(std::string_view, std::size_t)>;
    using Barrier = std::function<void(Phase)>;
    void run(std::size_t workers, const Work& work, const Barrier& merge = {}) const;

private:
    struct Wave {
        Phase phase;
        bool caller_only;
        std::vector<std::size_t> systems;
        std::size_t count;
    };
    std::vector<SystemSpec> systems_;
    std::vector<Wave> waves_;
};

const Schedule& counter_schedule();

// now_ns 由平台層的單調時鐘提供。只扣除已提交步，失敗和超額步均保留。
class RealtimeClock {
public:
    struct Work { std::uint64_t ready, debt; };
    RealtimeClock(std::uint64_t numerator, std::uint64_t denominator,
                  std::uint64_t now_ns);
    Work poll(std::uint64_t now_ns, std::uint64_t budget);
    void set_paused(bool paused, std::uint64_t now_ns);
    void commit(std::uint64_t completed);

private:
    void advance(std::uint64_t now_ns);
    std::uint64_t period_, scale_, last_;
    std::uint64_t pending_ = 0, remainder_ = 0, offered_ = 0;
    bool paused_ = false;
};

} // namespace b3d
