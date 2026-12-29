#include "memory.hpp"

#include <algorithm>
#include <bit>
#include <map>
#include <mutex>
#include <new>

namespace b3d {

MemoryLimit::MemoryLimit(const char* reason, std::size_t requested, std::size_t available)
    : std::runtime_error(reason), requested_bytes(requested), available_bytes(available) {}

using OwnerKey = std::pair<MemoryKind, std::string>;

struct MemoryBudget::Ledger {
    struct Allocation {
        MemoryKind kind;
        std::size_t bytes;
        std::map<OwnerKey, std::size_t> holders;
        std::size_t readers{};
    };
    std::mutex mutex;
    MemoryStats totals;
    std::uint64_t next_id{1};
    std::map<std::uint64_t, Allocation> allocations;

    [[noreturn]] void reject(const char* reason, std::size_t bytes) {
        ++totals.rejections;
        totals.last_rejection = reason;
        throw MemoryLimit(reason, bytes, totals.limit_bytes - totals.used_bytes);
    }

    void pin(Allocation& page, const OwnerKey& key) {
        ++page.holders[key];
        if (key.first == MemoryKind::Snapshot && ++page.readers == 1) {
            totals.borrowed_bytes += page.bytes;
            totals.peak_borrowed_bytes = std::max(totals.peak_borrowed_bytes,
                                                   totals.borrowed_bytes);
        }
    }
};

struct MemoryLease::Claim {
    std::shared_ptr<MemoryBudget::Ledger> ledger;
    OwnerKey key;
    std::size_t bytes;
    std::uint64_t id{};

    Claim(std::shared_ptr<MemoryBudget::Ledger> book, OwnerKey owner, std::size_t amount)
        : ledger(std::move(book)), key(std::move(owner)), bytes(amount) {}

    ~Claim() {
        if (!id) return;
        std::lock_guard lock(ledger->mutex);
        const auto it = ledger->allocations.find(id);
        auto& page = it->second;
        auto& totals = ledger->totals;
        const auto holder = page.holders.find(key);
        if (--holder->second == 0) page.holders.erase(holder);
        if (key.first == MemoryKind::Snapshot && --page.readers == 0)
            totals.borrowed_bytes -= bytes;
        if (page.holders.empty()) {
            totals.used_bytes -= bytes;
            totals.by_kind[static_cast<std::size_t>(page.kind)] -= bytes;
            ledger->allocations.erase(it);
        }
    }
};

std::size_t MemoryLease::size() const noexcept { return claim_ ? claim_->bytes : 0; }
MemoryKind MemoryLease::kind() const { return claim_->key.first; }

MemoryLease MemoryLease::attach(std::string owner, MemoryKind kind) const {
    if (owner.empty()) throw std::invalid_argument("memory.owner");
    auto alias = std::make_shared<Claim>(claim_->ledger, OwnerKey{kind, std::move(owner)}, size());
    auto& ledger = *claim_->ledger;
    std::lock_guard lock(ledger.mutex);
    ledger.pin(ledger.allocations.at(claim_->id), alias->key);
    alias->id = claim_->id;
    return MemoryLease(std::move(alias));
}

MemoryLease MemoryLease::duplicate() const {
    return MemoryBudget::charge(claim_->ledger, kind(), claim_->key.second, size());
}

MemoryBudget::MemoryBudget(std::size_t limit) : ledger_(std::make_shared<Ledger>()) {
    ledger_->totals.limit_bytes = limit;
}

MemoryLease MemoryBudget::charge(const std::shared_ptr<Ledger>& ledger, MemoryKind kind,
                                 std::string owner, std::size_t bytes) {
    const auto index = static_cast<std::size_t>(kind);
    if (index >= static_cast<std::size_t>(MemoryKind::Count) || owner.empty())
        throw std::invalid_argument("memory.kind_or_owner");
    auto claim = std::make_shared<MemoryLease::Claim>(
        ledger, OwnerKey{kind, std::move(owner)}, bytes);
    std::lock_guard lock(ledger->mutex);
    auto& totals = ledger->totals;
    if (bytes > totals.limit_bytes - totals.used_bytes) ledger->reject("budget_exceeded", bytes);
    if (!ledger->next_id) ledger->reject("allocation_id_exhausted", bytes);
    Ledger::Allocation page{kind, bytes, {}};
    page.holders.emplace(claim->key, 1);
    if (kind == MemoryKind::Snapshot) page.readers = 1;
    ledger->allocations.emplace(ledger->next_id, std::move(page));
    claim->id = ledger->next_id++;
    totals.used_bytes += bytes;
    totals.by_kind[index] += bytes;
    totals.peak_bytes = std::max(totals.peak_bytes, totals.used_bytes);
    if (kind == MemoryKind::Snapshot) {
        totals.borrowed_bytes += bytes;
        totals.peak_borrowed_bytes = std::max(totals.peak_borrowed_bytes, totals.borrowed_bytes);
    }
    return MemoryLease(std::move(claim));
}

MemoryLease MemoryBudget::reserve(MemoryKind kind, std::string owner, std::size_t bytes) const {
    return charge(ledger_, kind, std::move(owner), bytes);
}

void MemoryBlock::Deleter::operator()(std::byte* data) const noexcept {
    ::operator delete(data, std::align_val_t{alignment});
}

MemoryBlock::MemoryBlock(MemoryLease lease, std::size_t alignment)
    : lease_(std::move(lease)),
      data_(static_cast<std::byte*>(::operator new(lease_.size(), std::align_val_t{alignment})),
            Deleter{alignment}) {}

MemoryBlock MemoryBudget::allocate(MemoryKind kind, std::string owner, std::size_t count,
                                   std::size_t stride, std::size_t alignment) const {
    if (!std::has_single_bit(alignment)) throw std::invalid_argument("memory.alignment");
    if (!count || !stride) throw std::invalid_argument("memory.size");
    alignment = std::max(alignment, alignof(std::max_align_t));
    constexpr auto largest = (std::numeric_limits<std::size_t>::max)();
    if (count > (largest - alignment) / stride) {
        std::lock_guard lock(ledger_->mutex);
        ledger_->reject("allocation_overflow", largest);
    }
    auto lease = reserve(kind, std::move(owner), count * stride);
    try {
        return MemoryBlock(std::move(lease), alignment);
    } catch (const std::bad_alloc&) {
        std::lock_guard lock(ledger_->mutex);
        ledger_->reject("allocation_failed", count * stride);
    }
}

void MemoryBudget::record_wait(std::uint64_t nanoseconds) const {
    std::lock_guard lock(ledger_->mutex);
    auto& totals = ledger_->totals;
    ++totals.waits;
    totals.wait_ns += std::min(nanoseconds, (std::numeric_limits<std::uint64_t>::max)() -
                                             totals.wait_ns);
}

MemoryStats MemoryBudget::stats() const {
    std::lock_guard lock(ledger_->mutex);
    auto result = ledger_->totals;
    for (const auto& [id, allocation] : ledger_->allocations) {
        for (const auto& [key, count] : allocation.holders)
            result.holders.push_back({id, key.first, key.second, allocation.bytes, count});
    }
    return result;
}

} // namespace b3d
