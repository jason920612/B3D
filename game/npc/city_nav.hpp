#pragma once
#include "physics/world.hpp"
#include <algorithm>
#include <limits>
#include <map>
#include <set>

namespace b3d::npc {
// A06 的固定導航版本。全區均就緒，無額外條件或動態阻擋。
// 地圖或阻擋版本改變時重新建立。每次查詢各自投影、搜尋並回溯走廊。
class CityNav {
    using V=physics::V;
    using Cost=std::int64_t;
    struct Edge { size_t to; Cost cost; };
    struct Node {
        std::string id;
        size_t cell;
        V pos;
        bool open;
        std::vector<Edge> edges;
    };
    std::vector<Node> nodes;
    std::map<std::string,size_t,std::less<>> cells;
    std::vector<std::vector<size_t>> incoming,by_cell;
    double limit;

    size_t project(size_t cell,V p) const {
        size_t key=nodes.size();
        double best=limit;
        for(size_t i:by_cell[cell]) {
            auto d=nodes[i].pos-p;
            double length=std::hypot(d.x,d.y,d.z);
            if(length<best || (key==nodes.size() && length==best)) {
                key=i;
                best=length;
            }
        }
        if(key==nodes.size()) throw Error("INVALID_ARGUMENT","Invalid navigation input",{{"field","endpoint projection"}});
        return key;
    }
public:
    explicit CityNav(const J& state) {
        const auto& nav=state.at("nav");
        limit=nav.at("projection_m");
        auto blocks=nav.at("blocked_ids").get<std::set<std::string>>();
        for(const auto& [id,tile]:nav.at("tile_digests").items()) cells.emplace(id,cells.size());
        incoming.resize(cells.size());
        by_cell.resize(cells.size());
        std::map<std::string,size_t> indices;
        // JSON 物件按 ID 排序，索引同時保留投影與同成本佇列的平手順序。
        for(const auto& [id,node]:nav.at("nodes").items()) {
            indices.emplace(id,nodes.size());
            nodes.push_back({id,cells.at(node.at("cell_id").get<std::string>()),node.at("position_m").get<V>(),
                !blocks.contains(node.at("surface_id").get<std::string>()),{}});
            by_cell[nodes.back().cell].push_back(nodes.size()-1);
        }
        for(auto& n:nodes) {
            for(const auto& edge:nav.at("nodes").at(n.id).at("edges")) {
                auto to=indices.at(edge.at("to").get<std::string>());
                if(n.cell!=nodes[to].cell) incoming[nodes[to].cell].push_back(n.cell);
                const auto& link=edge.at("link");
                if(!link.is_null() && (link.at("condition")!="" || blocks.contains(link.at("id").get<std::string>()))) continue;
                n.edges.push_back({to,edge.at("cost").get<Cost>()});
            }
        }
    }
    struct PathResult {
        size_t regions{},expanded{};
        Cost cost{};
        std::vector<size_t> corridor;
    };
private:
    struct Scratch {
        std::vector<unsigned char> region;
        std::vector<size_t> frontier,prev;
        std::vector<Cost> dist;
        std::vector<std::pair<Cost,size_t>> heap;
        PathResult result;
    };
    // 同一工作者可輪流查不同城市。僅重用容量，每次查詢重新初始化搜尋狀態。
    const PathResult& query(std::string_view from,V p,std::string_view to,V goal) const {
        static thread_local Scratch scratch;
        auto& [region,frontier,prev,dist,heap,result]=scratch;
        result.regions=result.expanded=0;
        result.cost=0;
        result.corridor.clear();
        auto a=cells.find(from),b=cells.find(to);
        if(a==cells.end() || b==cells.end()) return result;
        auto src=project(a->second,p),dst=project(b->second,goal);
        region.assign(cells.size(),0);
        frontier.assign(1,b->second);
        region[b->second]=1;
        for(size_t i=0;i<frontier.size();++i) {
            for(auto c:incoming[frontier[i]]) if(!region[c]) {
                region[c]=1;
                frontier.push_back(c);
            }
        }
        result.regions=frontier.size();
        if(!region[a->second] || !nodes[src].open || !nodes[dst].open) return result;
        // 與 find_path 一致，特殊連結可免費通行，A* 的啟發值取零。
        dist.assign(nodes.size(),std::numeric_limits<Cost>::max());
        prev.assign(nodes.size(),nodes.size());
        heap.clear();
        heap.emplace_back(0,src);
        dist[src]=0;
        while(!heap.empty() && result.expanded<250000) {
            std::pop_heap(heap.begin(),heap.end(),std::greater<>{});
            auto [g,id]=heap.back();
            heap.pop_back();
            if(g!=dist[id]) continue;
            ++result.expanded;
            if(id==dst) {
                result.cost=g;
                for(;;id=prev[id]) {
                    result.corridor.push_back(id);
                    if(id==src) break;
                }
                std::reverse(result.corridor.begin(),result.corridor.end());
                break;
            }
            for(auto e:nodes[id].edges) {
                if(!region[nodes[e.to].cell] || !nodes[e.to].open || g+e.cost>=dist[e.to]) continue;
                dist[e.to]=g+e.cost;
                prev[e.to]=id;
                heap.emplace_back(dist[e.to],e.to);
                std::push_heap(heap.begin(),heap.end(),std::greater<>{});
            }
        }
        return result;
    }
public:
    const std::string& node_id(size_t i) const { return nodes.at(i).id; }
    PathResult search(std::string_view from,V p,std::string_view to,V goal) const {
        return query(from,p,to,goal);
    }
    bool complete(std::string_view from,V p,std::string_view to,V goal) const {
        return !query(from,p,to,goal).corridor.empty();
    }
};
}
