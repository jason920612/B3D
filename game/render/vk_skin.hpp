#pragma once
#include "vk_resources.hpp"
#include "m13_skin_spv.h"

namespace b3d::render::vk {
// 僅在第一次要求骨架變形時建立。前一幀的 fence 已完成才會覆寫資料或重綁描述集。
struct SkinPipeline {
    VkDevice dev{};
    VkPipeline handle{};
    VkPipelineLayout layout{};
    VkDescriptorSetLayout setLayout{};
    VkDescriptorPool pool{};
    VkDescriptorSet set{};
    VkDeviceSize maxRange{};
    uint32_t maxGroups{};
    Buffer source, output;

    ~SkinPipeline() {
        if (!dev) return;
        vkDestroyPipeline(dev, handle, nullptr);
        vkDestroyPipelineLayout(dev, layout, nullptr);
        vkDestroyDescriptorPool(dev, pool, nullptr);
        vkDestroyDescriptorSetLayout(dev, setLayout, nullptr);
    }

    void init(const Device& gpu) {
        if (!gpu.info.at("queues").at(gpu.family).at("compute").get<bool>())
            throw Error("CAPABILITY_UNAVAILABLE","Vulkan graphics queue cannot dispatch animation");
        VkPhysicalDeviceProperties props{};
        vkGetPhysicalDeviceProperties(gpu.physical, &props);
        maxRange = props.limits.maxStorageBufferRange;
        maxGroups = props.limits.maxComputeWorkGroupCount[0];
        dev = gpu.device;
        VkDescriptorSetLayoutBinding bindings[] = {
            {0,VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr},
            {1,VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1,VK_SHADER_STAGE_COMPUTE_BIT,nullptr}};
        VkDescriptorSetLayoutCreateInfo dc{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
        dc.bindingCount = 2;
        dc.pBindings = bindings;
        check(vkCreateDescriptorSetLayout(dev,&dc,nullptr,&setLayout),"vkCreateDescriptorSetLayout(skin)");
        VkDescriptorPoolSize size{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,2};
        VkDescriptorPoolCreateInfo pc{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
        pc.maxSets = 1;
        pc.poolSizeCount = 1;
        pc.pPoolSizes = &size;
        check(vkCreateDescriptorPool(dev,&pc,nullptr,&pool),"vkCreateDescriptorPool(skin)");
        VkDescriptorSetAllocateInfo alloc{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
        alloc.descriptorPool = pool;
        alloc.descriptorSetCount = 1;
        alloc.pSetLayouts = &setLayout;
        check(vkAllocateDescriptorSets(dev,&alloc,&set),"vkAllocateDescriptorSets(skin)");
        VkPipelineLayoutCreateInfo lc{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
        lc.setLayoutCount = 1;
        lc.pSetLayouts = &setLayout;
        check(vkCreatePipelineLayout(dev,&lc,nullptr,&layout),"vkCreatePipelineLayout(skin)");

        // DXC 的內嵌陣列不保證 uint32_t 對齊。
        static_assert(sizeof(m13_skin_spv)%4 == 0);
        std::vector<uint32_t> words(sizeof(m13_skin_spv)/4);
        std::memcpy(words.data(),m13_skin_spv,sizeof(m13_skin_spv));
        VkShaderModuleCreateInfo sm{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
        sm.codeSize = sizeof(m13_skin_spv);
        sm.pCode = words.data();
        VkShaderModule shader{};
        check(vkCreateShaderModule(dev,&sm,nullptr,&shader),"vkCreateShaderModule(skin)");
        VkComputePipelineCreateInfo ci{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
        ci.layout = layout;
        ci.stage = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,nullptr,0,
                    VK_SHADER_STAGE_COMPUTE_BIT,shader,"CSMain",nullptr};
        const auto status = vkCreateComputePipelines(dev,nullptr,1,&ci,nullptr,&handle);
        vkDestroyShaderModule(dev,shader,nullptr);
        check(status,"vkCreateComputePipelines(skin)");
    }

    void prepare(const Device& gpu, const Scene& scene) {
        const size_t count = scene.vertices.size();
        if (!count || scene.skin_rows.front()[0] != static_cast<float>(count))
            throw Error("INVALID_ARGUMENT","Vulkan skin vertex count mismatch");
        const auto inputSize = scene.skin_rows.size()*sizeof(scene.skin_rows.front());
        const auto outputSize = count*sizeof(Vertex);
        if (inputSize>maxRange || outputSize>maxRange || (count+63)/64>maxGroups)
            throw Error("RESOURCE_EXHAUSTED","Vulkan skin buffer or dispatch exceeds device limits");
        source.upload(gpu,scene.skin_rows,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT);
        output.reserve(gpu,outputSize,VK_BUFFER_USAGE_STORAGE_BUFFER_BIT|VK_BUFFER_USAGE_VERTEX_BUFFER_BIT);
        VkDescriptorBufferInfo in{source.handle,0,inputSize}, out{output.handle,0,outputSize};
        VkWriteDescriptorSet writes[] = {
            {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,nullptr,set,0,0,1,VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,nullptr,&in},
            {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,nullptr,set,1,0,1,VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,nullptr,&out}};
        vkUpdateDescriptorSets(dev,2,writes,0,nullptr);
    }

    void dispatch(VkCommandBuffer cmd, size_t count, bool readback) const {
        vkCmdBindPipeline(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,handle);
        vkCmdBindDescriptorSets(cmd,VK_PIPELINE_BIND_POINT_COMPUTE,layout,0,1,&set,0,nullptr);
        vkCmdDispatch(cmd,static_cast<uint32_t>((count+63)/64),1,1);
        // 繪製和讀回都使用同一個完整的 Vertex 串流。CPU 會在等待 fence 後才讀。
        VkBufferMemoryBarrier barrier{VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER};
        barrier.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
        barrier.dstAccessMask = VK_ACCESS_VERTEX_ATTRIBUTE_READ_BIT;
        barrier.srcQueueFamilyIndex = barrier.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        barrier.buffer = output.handle;
        barrier.size = count*sizeof(Vertex);
        VkPipelineStageFlags stages = VK_PIPELINE_STAGE_VERTEX_INPUT_BIT;
        if (readback) {
            stages |= VK_PIPELINE_STAGE_HOST_BIT;
            barrier.dstAccessMask |= VK_ACCESS_HOST_READ_BIT;
        }
        vkCmdPipelineBarrier(cmd,VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,stages,
                             0,0,nullptr,1,&barrier,0,nullptr);
    }

    void read(Frame& frame, size_t count) const {
        const auto* bytes = static_cast<const char*>(output.mapped);
        frame.skin_positions.resize(count);
        for (size_t i=0; i<count; ++i)
            std::memcpy(frame.skin_positions[i].data(),bytes+i*sizeof(Vertex)+offsetof(Vertex,position),
                        sizeof(Vertex::position));
    }
};
}
