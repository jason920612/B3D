#include "api.hpp"
#include "capture.hpp"
#include <chrono>
#ifdef _WIN32
#define VK_USE_PLATFORM_WIN32_KHR
#endif
#include <vulkan/vulkan.h>
#include "vk_pipeline.hpp"
#if defined(B3D_RENDER) && defined(B3D_HAS_ANIMATION) && defined(_WIN32)
#define B3D_VK_SKIN 1
#include "vk_skin.hpp"
#endif
#ifdef _WIN32
#include "vk_wsi.hpp"
#endif

namespace b3d::render::vk {
#ifndef _WIN32
// Linux 玩家不連結 Windows 擷取測試服務。
static void inject_device_loss(std::string_view) {}
#endif
void check(VkResult result, const char* op) {
    if (result == VK_SUCCESS) return;
    J details{{"vk_result", int(result)}, {"call",op}};
    if (result == VK_ERROR_DEVICE_LOST) {
        details["reason"] = "device_lost";
        throw Error("WORKER_LOST", op, details);
    }
    if (result == VK_TIMEOUT || result == VK_NOT_READY) throw Error("WAIT_TIMEOUT", op, details);
    if (result == VK_ERROR_OUT_OF_DEVICE_MEMORY || result == VK_ERROR_OUT_OF_HOST_MEMORY ||
        result == VK_ERROR_TOO_MANY_OBJECTS) throw Error("RESOURCE_EXHAUSTED", op, details);
    throw Error("CAPABILITY_UNAVAILABLE", op, details);
}

using Clock = std::chrono::steady_clock;
double elapsed(Clock::time_point begin, Clock::time_point end = Clock::now()) {
    return std::chrono::duration<double,std::milli>(end - begin).count();
}

class Backend final : public render::Device {
    vk::Device gpu;
    Config config;
#ifdef _WIN32
    Wsi wsi;
#endif
    Pipeline pipeline;
#ifdef B3D_VK_SKIN
    std::unique_ptr<SkinPipeline> skin;
#endif
    VkCommandPool pool{};
    VkCommandBuffer cmd{};
    VkFence fence{};
    VkQueryPool queries{};
    uint64_t serial{};
    bool retired{};
    const char* phase = "init";
    VkExtent2D extent{};
    Buffer vertices, indices, instances, constants, staging, readbacks[5];
    Image textures, depth, targets[5];
    std::string asset;

    uint64_t allocated() const {
        uint64_t bytes = vertices.bytes + indices.bytes + instances.bytes + constants.bytes +
                         staging.bytes + textures.bytes + depth.bytes;
        for (const auto& b : readbacks) bytes += b.bytes;
        for (const auto& t : targets) bytes += t.bytes;
#ifdef B3D_VK_SKIN
        if (skin) bytes += skin->source.bytes + skin->output.bytes;
#endif
        return bytes;
    }

    bool copyPlane(size_t i) const { return (i==4)==config.display_only; }

    void prepare(const Scene& scene, uint32_t w, uint32_t h, bool readback, bool upload) {
#ifdef B3D_VK_SKIN
        if (!scene.skin_rows.empty()) {
            if (!skin) {
                auto next = std::make_unique<SkinPipeline>();
                next->init(gpu);
                skin = std::move(next);
            }
            skin->prepare(gpu,scene);
        }
#endif
        if (extent.width != w || extent.height != h) {
            extent = {};
            for (size_t i=0; i<std::size(targets); ++i)
                targets[i].create(gpu, targetFormats[i], w, h, VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT |
                                  VK_IMAGE_USAGE_TRANSFER_SRC_BIT);
            depth.create(gpu, VK_FORMAT_D32_SFLOAT, w, h, VK_IMAGE_USAGE_DEPTH_STENCIL_ATTACHMENT_BIT);
            extent = {w,h};
        }
        if (readback)
            for (size_t i=0; i<std::size(readbacks); ++i)
                if (copyPlane(i)) readbacks[i].reserve(gpu, planeSize[i]*w*h, VK_BUFFER_USAGE_TRANSFER_DST_BIT);
        if (upload) {
            asset.clear();
            vertices.upload(gpu, scene.vertices, VK_BUFFER_USAGE_VERTEX_BUFFER_BIT);
            indices.upload(gpu, scene.indices, VK_BUFFER_USAGE_INDEX_BUFFER_BIT);
            staging.upload(gpu, scene.rgba, VK_BUFFER_USAGE_TRANSFER_SRC_BIT);
            textures.create(gpu, VK_FORMAT_R8G8B8A8_SRGB, scene.texture_size, scene.texture_size,
                            VK_IMAGE_USAGE_SAMPLED_BIT|VK_IMAGE_USAGE_TRANSFER_DST_BIT, scene.texture_count);
        }
        instances.upload(gpu, scene.instances, VK_BUFFER_USAGE_VERTEX_BUFFER_BIT);
        constants.reserve(gpu, sizeof(Constants), VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT);
        std::memcpy(constants.mapped, &scene.constants, sizeof(Constants));
        if (upload) pipeline.update(constants.handle, textures.view);
    }

    void uploadTexture(const Scene& scene) {
        textures.transition(cmd, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
            VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, VK_ACCESS_TRANSFER_WRITE_BIT);
        VkBufferImageCopy copy{};
        copy.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT,0,0,scene.texture_count};
        copy.imageExtent = {scene.texture_size,scene.texture_size,1};
        vkCmdCopyBufferToImage(cmd, staging.handle, textures.handle, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &copy);
        textures.transition(cmd, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL,
            VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT,
            VK_ACCESS_TRANSFER_WRITE_BIT, VK_ACCESS_SHADER_READ_BIT);
    }

    void opaque(const Scene& scene, VkBuffer vertexStream) {
        VkRenderingAttachmentInfo colors[5]{};
        for (size_t i=0; i<std::size(colors); ++i) {
            targets[i].transition(cmd, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL,
                VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT,
                0, VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT);
            colors[i].sType = VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO;
            colors[i].imageView = targets[i].view;
            colors[i].imageLayout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL;
            colors[i].loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR;
            colors[i].storeOp = VK_ATTACHMENT_STORE_OP_STORE;
        }
        depth.transition(cmd, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL,
            VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,
            VK_PIPELINE_STAGE_EARLY_FRAGMENT_TESTS_BIT|VK_PIPELINE_STAGE_LATE_FRAGMENT_TESTS_BIT,
            0, VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_READ_BIT|VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT);
        VkRenderingAttachmentInfo z{VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO};
        z.imageView = depth.view;
        z.imageLayout = VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL;
        z.loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR;
        z.storeOp = VK_ATTACHMENT_STORE_OP_DONT_CARE;
        z.clearValue.depthStencil = {0.0f, 0};
        VkRenderingInfo rendering{VK_STRUCTURE_TYPE_RENDERING_INFO};
        rendering.renderArea.extent = extent;
        rendering.layerCount = 1;
        rendering.colorAttachmentCount = 5;
        rendering.pColorAttachments = colors;
        rendering.pDepthAttachment = &z;
        vkCmdBeginRendering(cmd, &rendering);
        vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, pipeline.handle);
        const float h = float(extent.height);
        VkViewport vp{0,h,float(extent.width),-h,0,1};
        vkCmdSetViewport(cmd, 0, 1, &vp);
        vkCmdSetScissor(cmd, 0, 1, &rendering.renderArea);
        vkCmdBindDescriptorSets(cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, pipeline.layout, 0, 1, &pipeline.set, 0, nullptr);
        VkBuffer streams[] = {vertexStream, instances.handle};
        VkDeviceSize offsets[] = {0,0};
        vkCmdBindVertexBuffers(cmd, 0, 2, streams, offsets);
        vkCmdBindIndexBuffer(cmd, indices.handle, 0, VK_INDEX_TYPE_UINT32);
        for (const auto& draw : scene.draws)
            vkCmdDrawIndexed(cmd, draw.index_count, draw.instance_count, draw.first_index, 0, draw.first_instance);
        vkCmdEndRendering(cmd);
    }

    void record(const Scene& scene, bool upload, bool readback, bool present) {
        check(vkResetCommandPool(gpu.device, pool, 0), "vkResetCommandPool");
        VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        begin.flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;
        check(vkBeginCommandBuffer(cmd, &begin), "vkBeginCommandBuffer");
        if (queries) {
            vkCmdResetQueryPool(cmd, queries, 0, 4);
            vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, queries, 0);
        }
        if (upload) uploadTexture(scene);
        if (queries) vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, queries, 1);
        VkBuffer vertexStream = vertices.handle;
#ifdef B3D_VK_SKIN
        if (!scene.skin_rows.empty()) {
            skin->dispatch(cmd,scene.vertices.size(),readback);
            vertexStream = skin->output.handle;
        }
#endif
        opaque(scene,vertexStream);
        if (queries) vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, queries, 2);
        for (size_t i=0; i<std::size(targets); ++i) {
            if (!(i==4 && present) && !(readback && copyPlane(i))) continue;
            targets[i].transition(cmd, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
                VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT,
                VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT, VK_ACCESS_TRANSFER_READ_BIT);
#ifdef _WIN32
            if (i==4 && present) wsi.record(cmd, targets[i].handle, extent.width, extent.height);
#endif
            if (readback && copyPlane(i)) {
                VkBufferImageCopy copy{};
                copy.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT,0,0,1};
                copy.imageExtent = {extent.width,extent.height,1};
                vkCmdCopyImageToBuffer(cmd, targets[i].handle, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
                                       readbacks[i].handle, 1, &copy);
            }
        }
        if (readback) {
            VkMemoryBarrier barrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
            barrier.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
            barrier.dstAccessMask = VK_ACCESS_HOST_READ_BIT;
            vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_HOST_BIT,
                                 0, 1, &barrier, 0, nullptr, 0, nullptr);
        }
        if (queries) vkCmdWriteTimestamp(cmd, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, queries, 3);
        check(vkEndCommandBuffer(cmd), "vkEndCommandBuffer");
    }

    void submit(bool present, J& metrics) {
        phase = "submit";
        VkSubmitInfo submission{VK_STRUCTURE_TYPE_SUBMIT_INFO};
        submission.commandBufferCount = 1;
        submission.pCommandBuffers = &cmd;
#ifdef _WIN32
        VkPipelineStageFlags waitStage = VK_PIPELINE_STAGE_TRANSFER_BIT;
        if (present) {
            submission.waitSemaphoreCount = submission.signalSemaphoreCount = 1;
            submission.pWaitSemaphores = &wsi.available;
            submission.pWaitDstStageMask = &waitStage;
            submission.pSignalSemaphores = &wsi.finished;
        }
#else
        (void)present;
#endif
        check(vkResetFences(gpu.device, 1, &fence), "vkResetFences");
        ++serial;
        inject_device_loss(phase);
        check(vkQueueSubmit(gpu.queue, 1, &submission, fence), "vkQueueSubmit");
#ifdef _WIN32
        if (present) {
            phase = "present";
            const auto start = Clock::now();
            const bool done = wsi.present(gpu.queue);
            const auto end = Clock::now();
            metrics["presented"] = done;
            metrics["present_wait_ms"] = elapsed(start, end);
            metrics["present_return_ns"] = std::chrono::duration_cast<std::chrono::nanoseconds>(
                end.time_since_epoch()).count();
            metrics["vsync"] = config.vsync;
            metrics["present_mode"] = config.vsync ? "FIFO" : "IMMEDIATE";
        }
#endif
        phase = "wait";
        const auto begin = Clock::now();
        auto status = vkWaitForFences(gpu.device, 1, &fence, VK_TRUE, 10'000'000'000ULL);
        if (status == VK_TIMEOUT) {
            auto current = vkGetFenceStatus(gpu.device, fence);
            if (current != VK_NOT_READY) status = current;
        }
        check(status, "vkWaitForFences");
        metrics["wait_ms"] = elapsed(begin);
        inject_device_loss(phase);
    }

    void timings(J& metrics) const {
        metrics["gpu_ms"] = nullptr;
        if (!queries) return;
        uint64_t ticks[4]{};
        check(vkGetQueryPoolResults(gpu.device,queries,0,4,sizeof(ticks),ticks,sizeof(uint64_t),
              VK_QUERY_RESULT_64_BIT|VK_QUERY_RESULT_WAIT_BIT), "vkGetQueryPoolResults");
        const uint64_t mask = UINT64_MAX >> (64-gpu.timestampBits);
        const auto ms = [&](size_t a,size_t b) {
            return double((ticks[b]-ticks[a]) & mask) * gpu.timestampPeriod / 1e6;
        };
        metrics["gpu_ms"] = ms(0,3);
        metrics["gpu_pass_ms"] = {{"upload",ms(0,1)},{"opaque",ms(1,2)},{"transfer",ms(2,3)}};
    }

public:
    void init(const Config& cfg) {
        config = cfg;
#ifdef _WIN32
        gpu.init(cfg.adapter_id, cfg.hwnd != nullptr, cfg.debug);
        gpu.info["generation"] = cfg.generation;
        if (cfg.hwnd) wsi.init(gpu.instance,gpu.physical,gpu.device,gpu.family,static_cast<HWND>(cfg.hwnd));
#else
        if (cfg.hwnd) throw Error("CAPABILITY_UNAVAILABLE","Vulkan player requires offscreen rendering");
        gpu.init(cfg.adapter_id, false, cfg.debug, cfg.display_only);
        gpu.info["generation"] = cfg.generation;
#endif
        pipeline.init(gpu.device,cfg.shader_dir);
        VkCommandPoolCreateInfo pc{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
        pc.queueFamilyIndex = gpu.family;
        check(vkCreateCommandPool(gpu.device, &pc, nullptr, &pool), "vkCreateCommandPool");
        VkCommandBufferAllocateInfo ai{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
        ai.commandPool = pool;
        ai.commandBufferCount = 1;
        check(vkAllocateCommandBuffers(gpu.device, &ai, &cmd), "vkAllocateCommandBuffers");
        VkFenceCreateInfo fc{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
        check(vkCreateFence(gpu.device, &fc, nullptr, &fence), "vkCreateFence");
        if (gpu.timestampBits) {
            VkQueryPoolCreateInfo qi{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
            qi.queryType = VK_QUERY_TYPE_TIMESTAMP;
            qi.queryCount = 4;
            check(vkCreateQueryPool(gpu.device, &qi, nullptr, &queries), "vkCreateQueryPool");
        }
    }
    ~Backend() override {
        if (!gpu.device) return;
        vkDeviceWaitIdle(gpu.device);
        vkDestroyCommandPool(gpu.device, pool, nullptr);
        vkDestroyFence(gpu.device, fence, nullptr);
        vkDestroyQueryPool(gpu.device, queries, nullptr);
    }
    J info() const override {
        J result = gpu.info;
        result["validation_errors"] = gpu.validationErrors.load();
        return result;
    }
    Frame draw(const Scene& scene, uint32_t w, uint32_t h, bool readback) override {
        if (retired) throw Error("WORKER_LOST","Retired Vulkan device",{{"reason","device_lost"}});
        Frame frame;
        const auto start = Clock::now();
        const auto limit = gpu.info.at("max_dimension").get<uint32_t>();
        auto& metrics = frame.metrics;
        metrics["presented"] = false;
        metrics["present_wait_ms"] = 0.0;
        if (config.hwnd && (!w || !h)) return frame;
        if (!w || !h || w>limit || h>limit || !scene.texture_size || scene.texture_size>limit ||
            !scene.texture_count || scene.rgba.size() != size_t(4)*scene.texture_size*scene.texture_size*scene.texture_count)
            throw Error("INVALID_ARGUMENT","Invalid Vulkan extent or texture array");
        try {
            phase = "upload";
            const bool upload = asset.empty() || asset != scene.asset_digest;
            prepare(scene,w,h,readback,upload);
            metrics["upload_ms"] = elapsed(start);
            const auto acquire = Clock::now();
#ifdef _WIN32
            const bool present = config.hwnd && wsi.acquire(w,h,config.vsync);
#else
            constexpr bool present = false;
#endif
            metrics["acquire_ms"] = elapsed(acquire);
            if (config.hwnd && !present && !readback) return frame;
            phase = "opaque";
            const auto recording = Clock::now();
            record(scene,upload,readback,present);
            metrics["record_ms"] = elapsed(recording);
            submit(present,metrics);
            asset = scene.asset_digest;
            phase = "readback";
            const auto copy = Clock::now();
            if (readback) {
                std::string* planes[] = {&frame.scene_linear,&frame.depth_m,&frame.normal_world,&frame.instance_id,&frame.display_rgba};
                for (size_t i=0; i<std::size(planes); ++i)
                    if (copyPlane(i)) planes[i]->assign(static_cast<const char*>(readbacks[i].mapped),planeSize[i]*w*h);
                inject_device_loss(phase);
            }
            uint64_t bytesRead = readback ? (config.display_only ? 4ull : 24ull)*w*h : 0;
#ifdef B3D_VK_SKIN
            if (!scene.skin_rows.empty()) {
                metrics["skin_vertices"] = scene.vertices.size();
                if (readback) {
                    skin->read(frame,scene.vertices.size());
                    bytesRead += scene.vertices.size()*sizeof(Vertex::position);
                }
            }
#endif
            metrics["readback_ms"] = elapsed(copy);
            metrics["readback_bytes"] = bytesRead;
            metrics["allocated_bytes"] = allocated();
            metrics["submission"] = serial;
            timings(metrics);
            metrics["validation_errors"] = gpu.validationErrors.load();
            metrics["cpu_ms"] = elapsed(start);
            if (gpu.validationErrors.load())
                throw Error("INVALID_ARGUMENT","Vulkan validation failed",metrics);
            return frame;
        } catch (Error& error) {
            if (error.code=="WORKER_LOST" || error.code=="WAIT_TIMEOUT") retired=true;
            error.details["last_pass"] = phase;
            error.details["submission"] = serial;
            error.details["generation"] = config.generation;
            error.details["adapter_id"] = gpu.info.at("adapter_id");
            error.details["driver"] = gpu.info.value("driver", J(nullptr));
            throw;
        }
    }
};
}

namespace b3d::render {
GPU make_vulkan(const Config& config) {
    auto backend = std::make_unique<vk::Backend>();
    backend->init(config);
    return backend;
}
}


