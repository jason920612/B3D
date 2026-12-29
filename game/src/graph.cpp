#include "graph.hpp"

#include <exception>
#include <limits>
#include <map>
#include <numeric>
#include <thread>

namespace b3d {
namespace {

using U64 = std::uint64_t;
constexpr U64 max_u64 = (std::numeric_limits<U64>::max)();

U64 checked_add(U64 a, U64 b) {
    if (max_u64 - a < b) throw std::overflow_error("clock tick count");
    return a + b;
}

// 以商和餘數執行精確加法，避免 nanoseconds * scale 在除法前溢位。
struct Elapsed { U64 ticks, fraction; };
Elapsed add(Elapsed a, Elapsed b, U64 period) {
    const U64 ticks = checked_add(a.ticks, b.ticks);
    const U64 gap = period - a.fraction;
    if (b.fraction >= gap) return {checked_add(ticks, 1), b.fraction - gap};
    return {ticks, a.fraction + b.fraction};
}

void check_collisions(const SystemSpec& a, const SystemSpec& b,
                      const std::vector<FieldAccess>& other, bool writing) {
    for (const auto& out : a.writes) {
        for (const auto& access : other) {
            if (out.field != access.field) continue;
            if (!out.partition.empty() && !access.partition.empty()
                && out.partition != access.partition) continue;
            if (writing && !out.merger.empty() && out.merger == access.merger) continue;
            throw std::invalid_argument("unordered access: " + a.id + " -> " +
                                        b.id + " field=" + out.field);
        }
    }
}

} // namespace

void parallel_for(std::size_t count, std::size_t workers,
                  const std::function<void(std::size_t)>& work) {
    if (!workers) throw std::invalid_argument("workers");
    if (count == 0) return;
    workers = std::min(count, workers);
    if (workers == 1) {
        for (std::size_t i = 0; i < count; ++i) work(i);
        return;
    }
    struct Failure { std::size_t index; std::exception_ptr error; };
    std::vector<Failure> failures(workers, {count, {}});
    const auto run = [&](std::size_t lane) {
        for (std::size_t i = lane;; i += workers) {
            try {
                work(i);
            } catch (...) {
                failures[lane] = {i, std::current_exception()};
                return;
            }
            if (count - i <= workers) return;
        }
    };
    {
        std::vector<std::jthread> pool;
        pool.reserve(workers - 1);
        for (std::size_t i = 1; i < workers; ++i) pool.emplace_back(run, i);
        run(0);
    }
    const auto first = std::ranges::min_element(failures, {}, &Failure::index);
    if (first->error) std::rethrow_exception(first->error);
}

U64 stream_seed(U64 seed, std::string_view system, std::size_t shard) noexcept {
    // 系統名稱和分片鍵按位元組混合，不依賴 std::hash 或排程次序。
    U64 h = 14695981039346656037ull ^ seed;
    for (char c : system) h = (h ^ static_cast<unsigned char>(c)) * 1099511628211ull;
    for (unsigned i = 0; i < 64; i += 8)
        h = (h ^ ((static_cast<U64>(shard) >> i) & 255)) * 1099511628211ull;
    return h;
}

Schedule::Schedule(std::vector<SystemSpec> systems) : systems_(std::move(systems)) {
    std::ranges::sort(systems_, {}, &SystemSpec::id);
    const auto n = systems_.size();
    std::map<std::string, std::size_t> index;
    std::vector<std::vector<bool>> reaches(n, std::vector<bool>(n));
    for (std::size_t i = 0; i < n; ++i) {
        const auto& s = systems_[i];
        if (s.id.empty() || !index.emplace(s.id, i).second)
            throw std::invalid_argument("invalid system id: " + s.id);
        if (s.shards == 0 || s.phase < Phase::input || s.phase > Phase::validate)
            throw std::invalid_argument("invalid phase/shards: " + s.id);
        for (const auto& field : s.reads)
            if (field.field.empty() || !field.merger.empty())
                throw std::invalid_argument("invalid read: " + s.id);
        for (const auto& field : s.writes)
            if (field.field.empty()) throw std::invalid_argument("invalid write: " + s.id);
        for (std::size_t j = 0; j < n; ++j)
            reaches[i][j] = s.phase < systems_[j].phase;
    }
    const auto lookup = [&](const std::string& id) {
        if (!index.contains(id)) throw std::invalid_argument("unknown system: " + id);
        return index.at(id);
    };
    for (std::size_t i = 0; i < n; ++i) {
        for (const auto& id : systems_[i].before) reaches[i][lookup(id)] = true;
        for (const auto& id : systems_[i].after) reaches[lookup(id)][i] = true;
    }
    // 遞移先後也可保護共享寫入。此矩陣只在系統宣告變動時重建。
    for (std::size_t k = 0; k < n; ++k)
        for (std::size_t i = 0; i < n; ++i)
            if (reaches[i][k])
                for (std::size_t j = 0; j < n; ++j)
                    if (reaches[k][j]) reaches[i][j] = true;
    for (std::size_t i = 0; i < n; ++i)
        if (reaches[i][i]) throw std::invalid_argument("dependency cycle: " + systems_[i].id);

    std::vector<std::size_t> pending(n, 0);
    for (std::size_t i = 0; i < n; ++i) {
        for (std::size_t j = 0; j < n; ++j) {
            if (reaches[i][j]) ++pending[j];
            else if (j > i && !reaches[j][i]) {
                const auto& a = systems_[i];
                const auto& b = systems_[j];
                check_collisions(a, b, b.writes, true);
                check_collisions(a, b, b.reads, false);
                check_collisions(b, a, a.reads, false);
            }
        }
    }
    std::size_t left = n;
    while (left > 0) {
        Wave wave{Phase::input, false, {}, 0};
        for (std::size_t i = 0; i < n; ++i) {
            if (pending[i]) continue;
            const auto& s = systems_[i];
            wave.phase = s.phase;
            wave.caller_only |= s.caller_only;
            if ((std::numeric_limits<std::size_t>::max)() - wave.count < s.shards)
                throw std::overflow_error("shards: " + s.id);
            wave.count += s.shards;
            wave.systems.push_back(i);
            pending[i] = n;
        }
        for (auto i : wave.systems)
            for (std::size_t j = 0; j < n; ++j)
                if (reaches[i][j]) --pending[j];
        left -= wave.systems.size();
        waves_.push_back(std::move(wave));
    }
}

void Schedule::run(std::size_t workers, const Work& work, const Barrier& merge) const {
    if (!workers) throw std::invalid_argument("workers");
    for (const auto& wave : waves_) {
        parallel_for(wave.count, wave.caller_only ? 1 : workers, [&](std::size_t i) {
            for (auto index : wave.systems) {
                const auto& system = systems_[index];
                if (i < system.shards) {
                    work(system.id, i);
                    return;
                }
                i -= system.shards;
            }
        });
        if (merge) merge(wave.phase);
    }
}

const Schedule& counter_schedule() {
    static const Schedule graph({
        {"input", Phase::input, {}, {{"input.add"}}},
        {"intent", Phase::intent, {{"input.add"}}, {{"intent.delta"}}},
        {"physics", Phase::physics, {}, {}},
        {"counter", Phase::post, {{"intent.delta"}}, {{"counter.value"}}},
        {"validate", Phase::validate, {{"counter.value"}}, {}}
    });
    return graph;
}

RealtimeClock::RealtimeClock(U64 numerator, U64 denominator, U64 now_ns) : last_(now_ns) {
    if (!numerator || !denominator) throw std::invalid_argument("clock step");
    const auto divisor = std::gcd(numerator, denominator);
    numerator /= divisor;
    denominator /= divisor;
    constexpr U64 ns = 1'000'000'000;
    const auto factor = std::gcd(ns, denominator);
    if (numerator > max_u64 / (ns / factor)) throw std::overflow_error("clock period");
    period_ = numerator * (ns / factor);
    scale_ = denominator / factor;
}

void RealtimeClock::advance(U64 now_ns) {
    if (now_ns < last_) throw std::invalid_argument("non-monotonic timestamp");
    if (!paused_) {
        const auto delta = now_ns - last_;
        Elapsed time{pending_, remainder_}, interval{delta / period_, delta % period_};
        for (auto units = scale_; units; units >>= 1) {
            if (units & 1) time = add(time, interval, period_);
            if (units > 1) interval = add(interval, interval, period_);
        }
        pending_ = time.ticks;
        remainder_ = time.fraction;
    }
    last_ = now_ns;
}

RealtimeClock::Work RealtimeClock::poll(U64 now_ns, U64 budget) {
    advance(now_ns);
    offered_ = paused_ ? 0 : std::min(budget, pending_);
    return {offered_, pending_ - offered_};
}

void RealtimeClock::set_paused(bool paused, U64 now_ns) {
    advance(now_ns);
    paused_ = paused;
    offered_ = 0;
}

void RealtimeClock::commit(U64 completed) {
    if (completed > offered_) throw std::invalid_argument("more ticks than offered");
    pending_ -= completed;
    offered_ = 0;
}

} // namespace b3d
