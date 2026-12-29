#pragma once
#include <condition_variable>
#include <exception>
#include <functional>
#include <mutex>
#include <stdexcept>
#include <thread>
#include <utility>
#include <vector>

namespace b3d::npc {
// 每階段由調度者及其餘常駐工作者共同領取。只等待真正領到工作的執行緒。
// 單一調度者呼叫 each，所有任務完成前不得釋放工作快照。
class CityWorkers {
    std::mutex mutex;
    std::condition_variable ready,done;
    std::function<void(size_t)> task;
    std::exception_ptr error;
    size_t failed_index{};
    size_t count{},next{},remaining{};
    bool stopping{};
    std::vector<std::jthread> workers;

    void claim(std::unique_lock<std::mutex>& lock) {
        while(next<count) {
            size_t index=next++;
            lock.unlock();
            std::exception_ptr failure;
            try { task(index); } catch(...) { failure=std::current_exception(); }
            lock.lock();
            if(failure && (!error || index<failed_index)) {
                error=failure;
                failed_index=index;
            }
            if(--remaining==0) done.notify_one();
        }
    }
    void run() {
        std::unique_lock lock(mutex);
        for(;;) {
            ready.wait(lock,[&]{return stopping || next<count;});
            if(stopping) return;
            claim(lock);
        }
    }
    void stop() {
        {
            std::lock_guard lock(mutex);
            stopping=true;
        }
        ready.notify_all();
        workers.clear();
    }
public:
    explicit CityWorkers(size_t lanes) {
        if(!lanes) throw std::invalid_argument("Expected at least one worker");
        try {
            for(size_t i=1;i<lanes;++i) workers.emplace_back([this]{run();});
        } catch(...) {stop();throw;}
    }
    ~CityWorkers() {stop();}
#ifdef _WIN32
    template<class F> void visit_helpers(F visit) {
        for(auto& worker:workers) visit(worker.native_handle());
    }
#endif
    template<class F> void each(size_t n,F&& work) {
        if(n<=1) {
            for(size_t i=0;i<n;++i) work(i);
            return;
        }
        if(workers.empty()) {
            std::exception_ptr first;
            for(size_t i=0;i<n;++i) {
                try { work(i); } catch(...) { if(!first) first=std::current_exception(); }
            }
            if(first) std::rethrow_exception(first);
            return;
        }
        std::unique_lock lock(mutex);
        task=std::forward<F>(work);
        next=0;
        count=remaining=n;
        error=nullptr;
        ready.notify_all();
        claim(lock);
        done.wait(lock,[&]{return !remaining;});
        task={};
        if(error) std::rethrow_exception(error);
    }
};
}
