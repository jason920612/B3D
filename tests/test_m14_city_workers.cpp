#include "npc/city_workers.hpp"
#include <atomic>
#include <array>
#include <iostream>

int main() {
    for(size_t n : {1,6,16}) {
        b3d::npc::CityWorkers pool(n);
        for(size_t wave=0;wave<70;++wave) {
            const size_t count=wave%69;
            std::array<std::atomic<unsigned>,68> hits{};
            bool caught=false;
            bool fail=wave==20;
            try {
                pool.each(count,[&](size_t index) {
                    hits.at(index).fetch_add(1);
                    if(fail && index==0) throw std::runtime_error("first");
                    if(fail && index==count/2) throw std::runtime_error("later");
                });
            } catch(const std::runtime_error& ex) {caught=std::string(ex.what())=="first";}
            if(caught!=fail) return 1;
            for(size_t i=0;i<hits.size();++i) if(hits[i].load()!=(i<count?1u:0u)) return 2;
        }
    }
    std::cout<<"210 waves: all jobs completed exactly once, failures propagated, next wave recovered\n";
}
