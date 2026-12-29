#pragma once
#include <condition_variable>
#include <exception>
#include <functional>
#include <mutex>
#include <stdexcept>
#include <thread>
#include <utility>
#include <vector>

namespace b3d {
// Reuse worker threads throughout a benchmark. Each wave has a barrier, so
// simulation samples never race a snapshot read from a later tick.
class BatchWorkers {
    std::mutex mutex;
    std::condition_variable ready,finished;
    std::function<void(size_t)> work;
    std::exception_ptr error;
    size_t count=0, wave=0, remaining=0;
    bool stopping=false;
    std::vector<std::jthread> workers;

    void run(size_t lane) {
        size_t seen=0;
        std::unique_lock lock(mutex);
        while(true) {
            ready.wait(lock,[&]{return stopping||seen!=wave;});
            if(stopping) return;
            seen=wave;
            lock.unlock();
            std::exception_ptr failure;
            try {
                for(size_t i=lane;i<count;i+=workers.size()) work(i);
            } catch(...) { failure=std::current_exception(); }
            lock.lock();
            if(failure) error=failure;
            if(--remaining==0) finished.notify_one();
        }
    }
    void shutdown() {
        {
            std::lock_guard lock(mutex);
            stopping=true;
        }
        ready.notify_all();
        workers.clear();
    }
public:
    explicit BatchWorkers(size_t lanes) {
        if(lanes==0) throw std::invalid_argument("Expected at least one worker");
        try {
            for(size_t i=0;i<lanes;++i) workers.emplace_back([this,i]{run(i);});
        } catch(...) { shutdown(); throw; }
    }
    ~BatchWorkers() { shutdown(); }
    void each(size_t n,std::function<void(size_t)> fn) {
        std::unique_lock lock(mutex);
        work=std::move(fn);
        count=n;
        error=nullptr;
        remaining=workers.size();
        ++wave;
        ready.notify_all();
        finished.wait(lock,[&]{return remaining==0;});
        work={};
        if(error) std::rethrow_exception(error);
    }
};
}
