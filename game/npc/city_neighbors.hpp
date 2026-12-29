#pragma once

#include "physics/world.hpp"
#include <algorithm>
#include <cstddef>
#include <vector>

namespace b3d::npc {

// 每街區、每輪建立一次。移動階段只讀取同一快照及排序，各工作者擁有自己的局部場景。
class CityNeighbors {
    struct Range { std::size_t first, last; };
    std::vector<Range> ranges_;
    std::size_t capacity_ = 1;

public:
    void prepare(const physics::Bodies& snapshot, const std::vector<std::size_t>& order) {
        ranges_.resize(snapshot.size());
        capacity_ = 1;
        std::size_t first = 0, last = 0;
        for(const auto index : order) {
            const double y = snapshot[index].p.y;
            // 含兩端的 ±3 公尺，與原先逐人 lower_bound 及上界判定一致。
            while(first < order.size() && snapshot[order[first]].p.y < y - 3.) ++first;
            while(last < order.size() && snapshot[order[last]].p.y <= y + 3.) ++last;
            ranges_[index] = {first, last};
            // 略過自身並保留一格給地面。
            capacity_ = std::max(capacity_, last - first);
        }
    }

    void scene_for(std::size_t index, const physics::Bodies& snapshot,
                   const std::vector<std::size_t>& order, physics::Bodies& scene) const {
        const auto [first, last] = ranges_[index];
        if(scene.capacity() < capacity_) scene.reserve(capacity_);
        std::size_t n = 1;
        for(auto j = first; j < last; ++j) {
            const auto other = order[j];
            if(other == index) continue;
            const auto& source = snapshot[other];
            if(n == scene.size()) {
                scene.push_back(source);
            } else {
                // 本街區使用固定的同型直立膠囊，保留形狀範本和已配置的控制器。
                auto& body = scene[n];
                body.entity_id = source.entity_id;
                body.body_id = source.body_id;
                body.shape_id = source.shape_id;
                body.p = source.p;
                body.v = source.v;
            }
            ++n;
        }
        scene.resize(n);
    }
};

} // namespace b3d::npc
