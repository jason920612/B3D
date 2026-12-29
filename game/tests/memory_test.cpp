#include "memory.hpp"

#include <atomic>
#include <barrier>
#include <cstdint>
#include <iostream>
#include <optional>
#include <thread>

namespace {
using namespace b3d;

void check(bool valid, const char* message) {
    if (!valid) throw std::runtime_error(message);
}

void pages() {
    MemoryBudget book(128);
    std::optional<MemoryView<int>> snapshot;
    {
        auto page = book.make_page_sized<int>("A", 64, 7);
        auto peer = page.share("B");
        snapshot = page.borrow("view-1");
        auto another = page.borrow("view-2");
        auto s = book.stats();
        check(s.used_bytes == 64 && s.holders.size() == 4 &&
              s.borrowed_bytes == 64, "shared page charged multiple times");
        check(s.holders.front().allocation_id == s.holders.back().allocation_id,
              "shared allocation identity");
        peer.write() = 9;
        check(snapshot->read() == 7 && page.read() == 7 && peer.read() == 9,
              "COW affected another instance");
        try {
            page.write() = 19;
            throw std::runtime_error("over-budget COW accepted");
        } catch (const MemoryLimit& e) {
            check(e.requested_bytes == 64 && e.available_bytes == 0, "quota details");
        }
        check(page.read() == 7 && another.read() == 7, "failed COW mutated state");
    }
    auto s = book.stats();
    check(snapshot->read() == 7 && s.used_bytes == 64 && s.peak_bytes == 128 &&
          s.holders.size() == 1 && s.holders.front().owner == "view-1",
          "page lost before reader returned");
    snapshot.reset();
    check(book.stats().used_bytes == 0 && book.stats().borrowed_bytes == 0, "snapshot leak");
    auto asset = book.make_asset<int>("world-a", 42);
    auto peer = asset.share("world-b");
    check(book.stats().used_bytes == sizeof(int) && &asset.read() == &peer.read(),
          "asset sharing");
}

void scratch() {
    MemoryBudget memory(2048);
    const auto host = memory.reserve(MemoryKind::Host, "host", 32);
    try {
        auto tick = memory.allocate(MemoryKind::Tick, "A", 8, 16, 64);
        auto task = memory.allocate(MemoryKind::Task, "A", 8, 16, 32);
        check(reinterpret_cast<std::uintptr_t>(tick.bytes().data()) % 64 == 0 &&
              tick.bytes().size() == 128 && task.bytes().size() == 128, "aligned scratch");
        tick.bytes().front() = std::byte{42};
        throw 1; // 模擬 tick 失敗，所有暫存必須釋放。
    } catch (int) {}
    check(memory.stats().used_bytes == host.size(), "scratch leaked after abort");
    try {
        auto p = memory.allocate(MemoryKind::Task, "bad", 2, 3, 7);
        throw std::runtime_error("invalid alignment");
    } catch (const std::invalid_argument&) {}
    try {
        auto p = memory.allocate(MemoryKind::Task, "bad", SIZE_MAX, 2);
        throw std::runtime_error("overflow accepted");
    } catch (const MemoryLimit&) {}
    memory.record_wait(15);
    memory.record_wait(20);
    const auto s = memory.stats();
    check(s.wait_ns == 35 && s.waits == 2 && s.last_rejection == "allocation_overflow" &&
          s.rejections == 1, "wait/rejection diagnostics");
}

void concurrent_budget() {
    MemoryBudget pool(128);
    std::barrier gate(4);
    std::atomic<int> accepted{};
    std::vector<std::jthread> threads;
    for (int i = 0; i < 4; ++i) {
        threads.emplace_back([&, i, budget = pool] {
            MemoryLease slot;
            try {
                slot = budget.reserve(MemoryKind::Task, std::to_string(i), 64);
                ++accepted;
            } catch (const MemoryLimit&) {}
            gate.arrive_and_wait();
            slot.reset();
        });
    }
    threads.clear();
    auto s = pool.stats();
    check(accepted == 2 && s.used_bytes == 0 && s.peak_bytes == 128 &&
          s.rejections == 2, "concurrent overcommit");
}
}

int main() {
    try {
        pages();
        scratch();
        concurrent_budget();
        std::cout << "memory: shared pages, COW, retention, scratch and quota OK\n";
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
