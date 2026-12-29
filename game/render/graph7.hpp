#pragma once
#include "api.hpp"

namespace b3d::render {
// 基線只有一條圖形佇列。每個版本獨立配置，禁止未宣告的原地更新。
enum class Use { cull, upload_src, upload_dst, vertex, color, depth, copy_src, copy_dst, present };
struct Access {
    std::string resource, format;
    uint32_t width, height;
    Use use;
    uint32_t version=1, first=0, count=1;
};
struct Pass {
    std::string name;
    std::vector<Access> accesses;
};
struct RenderGraph {
    std::vector<Pass> passes;
    std::vector<std::string> outputs; // 所需的終端 pass
    J compile() const;
};
RenderGraph baseline_graph(uint32_t width,uint32_t height,bool readback,bool present);
using GraphBuilder=std::function<RenderGraph(uint32_t,uint32_t,bool,bool)>;
GPU guard_device(GPU,const Config&,GraphBuilder build=baseline_graph);

// 由裝置工作者序列化存取。完成序號限定在同裝置世代內。
enum class Kind { device, frame, image, buffer, fence };
struct Handle {
    uint64_t owner, generation, slot, serial;
    Kind kind;
};
class Resources {
    struct Slot {
        uint64_t serial=0, fence=0;
        Kind kind{};
        bool live=false;
    };
    uint64_t owner_, generation_, completed_=0;
    std::vector<Slot> slots_;
public:
    explicit Resources(uint64_t generation);
    Resources(const Resources&)=delete;
    Resources& operator=(const Resources&)=delete;
    Handle acquire(Kind kind);
    void check(Handle handle,Kind expected) const;
    void retire(Handle handle,uint64_t fence);
    void complete(uint64_t generation,uint64_t fence);
    void invalidate();
};
}
