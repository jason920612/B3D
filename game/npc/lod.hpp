#pragma once
#include "src/api.hpp"
#include <array>
#include <vector>
#include <span>

namespace b3d::npc {
J configure(J& state, const J& parameters);
J lod_step(J& state, const J& parameters);

// 常駐伺服器可直接保留此物件，在提交點才匯出 JSON。
class LodPool {
    using Vec = std::array<double,3>;
    struct Member {
        std::string id, group, segment;
        Vec pos{}, end{};
        double speed{}, radius{}, progress{};
        Tick since{}, due{}, advanced{}, updates{};
        int level{};
        bool forced{}, waiting{};
        std::string reason;
    };
    J base;
    std::vector<Member> members;
    std::array<Tick,3> period;
    double nearIn, nearOut, midIn, midOut, margin;
    Tick dwell, last;
    size_t quota;
    // 相同來源下的穩定分級。快取只記索引，不參與存檔或跨實例共享。
    struct Schedule {
        std::vector<Vec> sources;
        std::array<std::vector<size_t>,3> tier;
        std::array<Tick,3> earliest{};
        bool valid=false;
    } schedule;
    struct Job { Vec pos; int next; bool required, due; };
    std::vector<Job> scratch;
    std::array<std::vector<size_t>,3> work;
public:
    using LandingCheck = std::function<bool(const std::string&,const Vec&,double)>;
    // 槽位只屬於同一個常駐池，成員變更時須重新綁定。
    struct Position { size_t slot; Vec value; };
    size_t slot(std::string_view id) const;
    explicit LodPool(const J& checkpoint);
    J step(const J& parameters, std::array<Tick,3>* work_ns=nullptr,
           std::array<Tick,3>* cpu_cycles=nullptr, std::span<const Position> positions={},
           const LandingCheck& landing={});
    J checkpoint() const;
};
}
