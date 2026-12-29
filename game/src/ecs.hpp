#pragma once

#include <cstddef>
#include <cstdint>
#include <map>
#include <memory>
#include <string>
#include <variant>
#include <vector>

#include <nlohmann/json.hpp>

namespace b3d {
class MemoryBudget;
}

namespace b3d::ecs {

#ifdef B3D_BENCH_PAGE_SIZE
inline constexpr std::size_t page_size = B3D_BENCH_PAGE_SIZE;
static_assert(B3D_BENCH_PAGE_SIZE > 0);
#else
inline constexpr std::size_t page_size = 64;
#endif

// M6 的資料欄為有號整數。結構、名稱和來源資訊不參與熱路徑。
using Components = std::map<std::string, std::int64_t>;
struct Source {
    std::string source_id, generation_key, override_layer;
};

// 局部代碼不可序列化。即使兩個工作者讀取相同存檔也不能互用代碼。
struct Handle {
    std::weak_ptr<const void> owner;
    std::uint64_t instance_generation;
    std::size_t slot;
    std::uint64_t slot_generation;
};

struct Create {
    std::string entity_id;  // 留空時按生成序列配發
    std::string name;
    Components components;
    Source source{};
    std::string parent{};
    std::vector<std::string> required_references{};
};
struct Destroy { Handle entity; };
struct Attach { Handle entity; std::string component; std::int64_t value; };
struct Detach { Handle entity; std::string component; };
struct Reparent { Handle entity; std::string parent; };  // 空字串解除父節點
using Command = std::variant<Create, Destroy, Attach, Detach, Reparent>;
using CommandBuffer = std::vector<Command>;

struct Query {
    std::vector<std::string> required{}, excluded{}, optional{};
};
struct Row {
    std::string entity_id;
    Components values;
};

class Registry {
    struct State;
public:
    class View {
        friend class Registry;
        View(const std::shared_ptr<State>& state, Query filter);
        std::weak_ptr<const State> state_;
        Query filter_;
    public:
        // 結構提交後失效。複製的列不含暫存位址，可交給後續階段。
        std::vector<Row> rows() const;
    };

    explicit Registry(std::string instance_id = "local", std::uint64_t generation = 1);
    Registry(std::string instance_id, std::uint64_t generation, const MemoryBudget& budget);
    Registry(const Registry&) = delete;
    Registry& operator=(const Registry&) = delete;
    Registry(Registry&&) noexcept = default;
    Registry& operator=(Registry&&) noexcept = default;

    // 每個實例由單一提交者在階段邊界寫入，回傳本批新建的穩定 ID。
    std::vector<std::string> commit(const CommandBuffer& commands);
    Handle lookup(const std::string& entity_id) const;
    std::string id(const Handle& handle) const;
    View query(Query filter = {}) const;
    nlohmann::json snapshot() const;

    Handle counter(const std::string& entity_id, std::int64_t initial_value);
    void set_counter(const Handle& handle, std::int64_t value);
    std::int64_t read_counter(const Handle& handle) const;

private:
    std::shared_ptr<State> state_;
};

} // namespace b3d::ecs
