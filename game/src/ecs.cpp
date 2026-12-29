#include "ecs.hpp"
#include "memory.hpp"

#include <algorithm>
#include <array>
#include <limits>
#include <set>
#include <stdexcept>
#include <utility>

namespace b3d::ecs {
namespace {
using Signature = std::vector<std::string>;
using Column = std::array<std::int64_t, page_size>;
using Indices = std::array<std::size_t, page_size>;
struct Page {
    MemoryPage<Indices> indices;
    std::map<std::string, MemoryPage<Column>> columns;
};
struct Group {
    std::vector<Page> pages;
    std::size_t size = 0;
};
struct Slot {
    std::uint64_t generation = 1;
    std::string id, name, parent;
    std::vector<std::string> references;
    Source source;
    Signature signature;
    std::size_t row = 0;
};
} // namespace

struct Registry::State {
    std::string instance;
    std::uint64_t generation;
    MemoryBudget budget;
    std::shared_ptr<const void> owner = std::make_shared<char>();
    std::uint64_t sequence = 0;
    std::vector<Slot> slots;
    std::vector<std::size_t> available;
    std::map<std::string, std::size_t> live;
    std::set<std::string> deleted;
    std::map<Signature, Group> groups;

    State(std::string instance_id, std::uint64_t gen, const MemoryBudget& quota)
        : instance(std::move(instance_id)), generation(gen), budget(quota) {
        if (instance.empty() || !generation) throw std::invalid_argument("ecs.instance");
    }

    const Slot& resolve(const Handle& h) const {
        if (h.owner.lock() != owner || h.instance_generation != generation ||
            h.slot >= slots.size() || slots[h.slot].generation != h.slot_generation ||
            slots[h.slot].id.empty())
            throw std::invalid_argument("ecs.stale_handle");
        return slots[h.slot];
    }

    Components values(const Slot& slot) const {
        const auto& page = groups.at(slot.signature).pages.at(slot.row / page_size);
        Components result;
        for (const auto& [name, column] : page.columns)
            result.emplace(name, column.read()[slot.row % page_size]);
        return result;
    }

    void insert(std::size_t index, const Components& components) {
        auto& slot = slots.at(index);
        slot.signature.clear();
        for (const auto& [key, value] : components) {
            if (key.empty()) throw std::invalid_argument("ecs.component");
            slot.signature.push_back(key);
        }
        auto& group = groups[slot.signature];
        slot.row = group.size++;
        const auto offset = slot.row % page_size;
        if (!offset) {
            Page page{budget.make_page<Indices>(instance), {}};
            for (const auto& key : slot.signature)
                page.columns.emplace(key, budget.make_page<Column>(instance));
            group.pages.push_back(std::move(page));
        }
        auto& page = group.pages.back();
        page.indices.write()[offset] = index;
        for (const auto& [key, value] : components)
            page.columns.at(key).write()[offset] = value;
    }

    // 用最後一列補洞，僅修正被搬動實體的行號，代碼和 ID 均保持原值。
    void erase_row(const Slot& slot) {
        auto& group = groups.at(slot.signature);
        const auto last = --group.size;
        if (slot.row != last) {
            auto& dst = group.pages.at(slot.row / page_size);
            const auto& src = group.pages.back();
            const auto offset = slot.row % page_size;
            const auto moved = src.indices.read()[last % page_size];
            dst.indices.write()[offset] = moved;
            slots.at(moved).row = slot.row;
            for (auto& [key, column] : dst.columns)
                column.write()[offset] = src.columns.at(key).read()[last % page_size];
        }
        if (!(last % page_size)) group.pages.pop_back();
        if (!group.size) groups.erase(slot.signature);
    }

    std::string create(const Create& command) {
        auto id = command.entity_id;
        if (id.empty()) {
            do {
                if (sequence == std::numeric_limits<std::uint64_t>::max())
                    throw std::overflow_error("ecs.spawn_sequence");
                id = "spawn/" + std::to_string(++sequence);
            } while (live.contains(id) || deleted.contains(id));
        }
        if (live.contains(id) || deleted.contains(id))
            throw std::invalid_argument("ecs.duplicate_id:" + id);
        std::size_t index;
        if (available.empty()) {
            index = slots.size();
            slots.emplace_back();
        } else {
            index = available.back();
            available.pop_back();
        }
        auto& slot = slots[index];
        slot.id = id;
        slot.name = command.name;
        slot.source = command.source;
        slot.references = command.required_references;
        slot.parent = command.parent;
        insert(index, command.components);
        live.emplace(id, index);
        return id;
    }

    void apply(const Destroy& command) {
        const auto& current = resolve(command.entity);
        erase_row(current);
        live.erase(current.id);
        deleted.insert(current.id);
        auto generation_before = current.generation;
        auto& slot = slots[command.entity.slot];
        slot = Slot{};
        if (generation_before < std::numeric_limits<std::uint64_t>::max()) {
            slot.generation = generation_before + 1;
            available.push_back(command.entity.slot);
        }
    }
    void apply(const Reparent& command) {
        resolve(command.entity);
        slots[command.entity.slot].parent = command.parent;
    }
    void apply(const Attach& command) {
        const auto& slot = resolve(command.entity);
        auto next = values(slot);
        if (!next.emplace(command.component, command.value).second)
            throw std::invalid_argument("ecs.duplicate_component:" + command.component);
        erase_row(slot);
        insert(command.entity.slot, next);
    }
    void apply(const Detach& command) {
        const auto& slot = resolve(command.entity);
        auto next = values(slot);
        if (!next.erase(command.component))
            throw std::invalid_argument("ecs.missing_component:" + command.component);
        erase_row(slot);
        insert(command.entity.slot, next);
    }
    // 按整批命令的最終狀態驗證，允許同批建立相依實體。
    void validate() const {
        enum Visit : unsigned char { unseen, active, done };
        std::vector<Visit> marks(slots.size(), unseen);
        std::vector<std::size_t> chain;
        for (const auto& [id, index] : live) {
            for (const auto& ref : slots[index].references)
                if (!live.contains(ref)) throw std::invalid_argument("ecs.dangling_reference:" + ref);
            auto cursor = index;
            while (marks[cursor] != done) {
                if (marks[cursor] == active)
                    throw std::invalid_argument("ecs.parent_cycle:" + slots[cursor].id);
                marks[cursor] = active;
                chain.push_back(cursor);
                const auto& parent = slots[cursor].parent;
                if (parent.empty()) break;
                if (!live.contains(parent)) throw std::invalid_argument("ecs.dangling_parent:" + parent);
                cursor = live.at(parent);
            }
            for (auto item : chain) marks[item] = done;
            chain.clear();
        }
    }
};

Registry::Registry(std::string instance_id, std::uint64_t generation)
    : Registry(std::move(instance_id), generation, MemoryBudget(std::numeric_limits<std::size_t>::max())) {}

Registry::Registry(std::string instance_id, std::uint64_t generation, const MemoryBudget& budget)
    : state_(std::make_shared<State>(std::move(instance_id), generation, budget)) {}

std::vector<std::string> Registry::commit(const CommandBuffer& commands) {
    std::vector<std::string> created;
    if (commands.empty()) return created;
    // 結構索引獨立暫存，各資料頁在首次寫入才複製。
    auto next = std::make_shared<State>(*state_);
    for (const auto& command : commands) {
        std::visit([&](const auto& change) {
            if constexpr (std::is_same_v<std::decay_t<decltype(change)>, Create>)
                created.push_back(next->create(change));
            else
                next->apply(change);
        }, command);
    }
    next->validate();
    state_.swap(next);
    return created;
}

Handle Registry::lookup(const std::string& entity_id) const {
    auto index = state_->live.at(entity_id);
    return {state_->owner, state_->generation, index, state_->slots[index].generation};
}

std::string Registry::id(const Handle& handle) const { return state_->resolve(handle).id; }

Registry::View::View(const std::shared_ptr<State>& state, Query filter)
    : state_(state), filter_(std::move(filter)) {}

Registry::View Registry::query(Query filter) const { return View(state_, std::move(filter)); }

std::vector<Row> Registry::View::rows() const {
    const auto state = state_.lock();
    if (!state) throw std::invalid_argument("ecs.expired_view");
    std::vector<Row> result;
    for (const auto& [keys, group] : state->groups) {
        auto has = [&](const auto& k) { return std::ranges::binary_search(keys, k); };
        if (!std::ranges::all_of(filter_.required, has) ||
            std::ranges::any_of(filter_.excluded, has)) continue;
        for (std::size_t i = 0; i < group.size; ++i) {
            const auto& page = group.pages[i / page_size];
            const auto offset = i % page_size;
            Row row{state->slots[page.indices.read()[offset]].id, {}};
            auto project = [&](const auto& key) {
                if (has(key)) row.values.emplace(key, page.columns.at(key).read()[offset]);
            };
            for (const auto& key : filter_.required) project(key);
            for (const auto& key : filter_.optional) project(key);
            result.push_back(std::move(row));
        }
    }
    std::ranges::sort(result, {}, &Row::entity_id);
    return result;
}

nlohmann::json Registry::snapshot() const {
    auto entities = nlohmann::json::array();
    for (const auto& [id, index] : state_->live) {
        const auto& slot = state_->slots[index];
        entities.push_back({{"entity_id", id}, {"name", slot.name}, {"parent", slot.parent},
            {"required_references", slot.references}, {"source_id", slot.source.source_id},
            {"generation_key", slot.source.generation_key}, {"override_layer", slot.source.override_layer},
            {"components", state_->values(slot)}});
    }
    return {{"entities", std::move(entities)}, {"spawn_sequence", state_->sequence},
            {"deleted", state_->deleted}};
}

Handle Registry::counter(const std::string& entity_id, std::int64_t initial_value) {
    auto created = commit({Create{entity_id, "counter", {{"counter", initial_value}}}});
    return lookup(created.front());
}

void Registry::set_counter(const Handle& handle, std::int64_t value) {
    const auto& slot = state_->resolve(handle);
    auto& page = state_->groups.at(slot.signature).pages.at(slot.row / page_size);
    page.columns.at("counter").write()[slot.row % page_size] = value;
}

std::int64_t Registry::read_counter(const Handle& handle) const {
    const auto& slot = state_->resolve(handle);
    const auto& page = state_->groups.at(slot.signature).pages.at(slot.row / page_size);
    return page.columns.at("counter").read()[slot.row % page_size];
}

} // namespace b3d::ecs
