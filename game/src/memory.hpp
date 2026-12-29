#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <memory>
#include <span>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace b3d {

enum class MemoryKind { Host, Asset, Instance, Tick, Task, Snapshot, Count };

struct MemoryHolder {
    std::uint64_t allocation_id;
    MemoryKind kind;
    std::string owner;
    std::size_t bytes;
    std::size_t references;
};

struct MemoryStats {
    std::size_t limit_bytes{}, used_bytes{}, peak_bytes{};
    // 實體預留只歸入原始類別。holders 包含共享實例與借閱者，不可再加總。
    std::array<std::size_t, static_cast<std::size_t>(MemoryKind::Count)> by_kind{};
    std::size_t borrowed_bytes{}, peak_borrowed_bytes{};
    std::uint64_t waits{}, wait_ns{}, rejections{};
    std::string last_rejection;
    std::vector<MemoryHolder> holders;
};

struct MemoryLimit final : std::runtime_error {
    std::size_t requested_bytes, available_bytes;
    MemoryLimit(const char* reason, std::size_t requested, std::size_t available);
};

class MemoryBudget;
template<class T> class MemoryPage;
template<class T> class MemoryView;

// 同一筆預留的所有副本歸還後才釋放。即使帳本的建立者已離開也有效。
class MemoryLease {
    struct Claim;
    std::shared_ptr<Claim> claim_;
    explicit MemoryLease(std::shared_ptr<Claim> claim) : claim_(std::move(claim)) {}
    MemoryLease attach(std::string owner, MemoryKind kind) const;
    MemoryKind kind() const;
    MemoryLease duplicate() const;
    friend class MemoryBudget;
    template<class T> friend class MemoryPage;
    template<class T> friend class MemoryView;
public:
    MemoryLease() = default;
    std::size_t size() const noexcept;
    void reset() noexcept { claim_.reset(); }
};

class MemoryBlock {
    struct Deleter {
        std::size_t alignment;
        void operator()(std::byte* data) const noexcept;
    };
    MemoryLease lease_;
    std::unique_ptr<std::byte, Deleter> data_;
    MemoryBlock(MemoryLease lease, std::size_t alignment);
    friend class MemoryBudget;
public:
    MemoryBlock(MemoryBlock&&) noexcept = default;
    MemoryBlock& operator=(MemoryBlock&&) = delete;
    std::span<std::byte> bytes() noexcept { return {data_.get(), lease_.size()}; }
};

template<class T>
class MemoryView {
    MemoryLease lease_;
    std::shared_ptr<const T> data_;
    friend class MemoryPage<T>;
    friend class MemoryBudget;
    MemoryView(MemoryLease lease, std::shared_ptr<const T> data)
        : lease_(std::move(lease)), data_(std::move(data)) {}
public:
    const T& read() const { return *data_; }
    MemoryView share(std::string owner) const {
        return {lease_.attach(std::move(owner), lease_.kind()), data_};
    }
};

// 以頁為單位寫入。每個寫入者持有自己的 handle，並在下一次分享前歸還可寫引用。
template<class T>
class MemoryPage {
    MemoryLease lease_;
    std::shared_ptr<T> data_;
    friend class MemoryBudget;
    MemoryPage(MemoryLease lease, std::shared_ptr<T> data)
        : lease_(std::move(lease)), data_(std::move(data)) {}
public:
    const T& read() const { return *data_; }
    T& write() {
        if (data_.use_count() > 1) {
            auto lease = lease_.duplicate();
            auto data = std::make_shared<T>(*data_);
            data_ = std::move(data);
            lease_ = std::move(lease);
        }
        return *data_;
    }
    MemoryPage share(std::string owner) const {
        return {lease_.attach(std::move(owner), MemoryKind::Instance), data_};
    }
    MemoryView<T> borrow(std::string owner) const {
        return {lease_.attach(std::move(owner), MemoryKind::Snapshot), data_};
    }
};

class MemoryBudget {
    struct Ledger;
    std::shared_ptr<Ledger> ledger_;
    friend class MemoryLease;
    static MemoryLease charge(const std::shared_ptr<Ledger>& ledger, MemoryKind kind,
                              std::string owner, std::size_t bytes);
public:
    explicit MemoryBudget(std::size_t limit_bytes);
    [[nodiscard]] MemoryLease reserve(MemoryKind kind, std::string owner, std::size_t bytes) const;
    [[nodiscard]] MemoryBlock allocate(MemoryKind kind, std::string owner, std::size_t count,
                                       std::size_t stride,
                                       std::size_t alignment = alignof(std::max_align_t)) const;
    // 頁的總額含固定資料及呼叫端估計的動態欄位容量。
    template<class T, class... Args>
    MemoryPage<T> make_page_sized(std::string owner, std::size_t bytes, Args&&... args) const {
        if (bytes < sizeof(T)) throw std::invalid_argument("page.bytes");
        auto lease = reserve(MemoryKind::Instance, std::move(owner), bytes);
        return {std::move(lease), std::make_shared<T>(std::forward<Args>(args)...)};
    }
    template<class T, class... Args>
    MemoryPage<T> make_page(std::string owner, Args&&... args) const {
        return make_page_sized<T>(std::move(owner), sizeof(T), std::forward<Args>(args)...);
    }
    template<class T, class... Args>
    MemoryView<T> make_asset(std::string owner, Args&&... args) const {
        auto lease = reserve(MemoryKind::Asset, std::move(owner), sizeof(T));
        return {std::move(lease), std::make_shared<const T>(std::forward<Args>(args)...)};
    }
    void record_wait(std::uint64_t nanoseconds) const;
    MemoryStats stats() const;
};

} // namespace b3d
