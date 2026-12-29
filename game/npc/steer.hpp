#pragma once
#include "src/api.hpp"
#include "physics/world.hpp"
namespace b3d::npc {
// 同街區持久保存，每步更新同輪快照。無通道、無外部障礙的 sample.v1。
struct SteerActor {
    std::string id;
    physics::V pos, velocity, desired, applied_delta, chosen;
    bool has_feedback=false;
    int stalls=0;
    double radius=.3, speed=4, acceleration=12, turn=6;
    bool permitted=true, obstacle=false;
    std::string action;
    size_t neighbors_truncated=0;
};
// 呼叫方保證 id 唯一。保留輸入順序，寫回 chosen、action 與停滯計數。
void steer_crowd(std::vector<SteerActor>& actors);
// 直街區共用按 (pos.y, 索引) 排序的物理快照索引，每街區一份暫存。
struct SteerScratch {
    struct Row {
        std::array<size_t,16> neighbors;
        int bin_x{},bin_y{};
        size_t count=0;
        bool brake=false;
    };
    std::vector<Row> rows;
    double range=2;
};
// prepare 後按原 actors 索引分派互斥的 [first,last)，全數完成才可 finish。
void prepare_crowd(std::vector<SteerActor>& actors,const std::vector<size_t>& order,SteerScratch& scratch);
void choose_crowd(std::vector<SteerActor>& actors,const std::vector<size_t>& order,SteerScratch& scratch,
                  size_t first,size_t last);
void finish_crowd(std::vector<SteerActor>& actors,SteerScratch& scratch);
// 在交易副本先綁定策略。即使本輪沒有近距離角色，也能在重開時驗鎖。
J bind_steering(J& state,const J& p);
// 每次送入同一實例的一輪完整近距離快照。只產生意圖，位置由 M9 回報。
J steer(J& state,const J& p);
}
