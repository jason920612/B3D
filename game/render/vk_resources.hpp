#pragma once
#include "vk_device.hpp"

namespace b3d::render::vk {
// 每個工作者只有一條圖形佇列。資源重配前上一幀的 fence 已完成。
struct Allocation {
    VkDevice device{};
    VkDeviceMemory memory{};
    VkDeviceSize bytes{};
    void allocate(const Device& gpu, VkMemoryRequirements req, VkMemoryPropertyFlags flags) {
        device = gpu.device;
        VkPhysicalDeviceMemoryProperties props{};
        vkGetPhysicalDeviceMemoryProperties(gpu.physical, &props);
        for (uint32_t i = 0; i < props.memoryTypeCount; ++i) {
            if (!(req.memoryTypeBits & (1u << i)) ||
                (props.memoryTypes[i].propertyFlags & flags) != flags) continue;
            VkMemoryAllocateInfo alloc{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
            alloc.allocationSize = req.size;
            alloc.memoryTypeIndex = i;
            check(vkAllocateMemory(device, &alloc, nullptr, &memory), "vkAllocateMemory");
            bytes = req.size;
            return;
        }
        throw Error("CAPABILITY_UNAVAILABLE", "No compatible Vulkan memory type");
    }
    Allocation() = default;
    Allocation(const Allocation&) = delete;
    Allocation& operator=(const Allocation&) = delete;
    void release() {
        if (memory) vkFreeMemory(device, memory, nullptr);
        memory = nullptr;
        bytes = 0;
    }
    ~Allocation() { release(); }
};

struct Buffer : Allocation {
    VkBuffer handle{};
    void* mapped{};
    VkDeviceSize capacity{};
    void clear() {
        if (mapped) vkUnmapMemory(device, memory);
        if (handle) vkDestroyBuffer(device, handle, nullptr);
        handle = nullptr;
        mapped = nullptr;
        capacity = 0;
        release();
    }
    ~Buffer() { clear(); }
    void reserve(const Device& gpu, VkDeviceSize size, VkBufferUsageFlags usage) {
        size = std::max<VkDeviceSize>(size, 4);
        if (capacity >= size) return;
        clear();
        device = gpu.device;
        VkBufferCreateInfo ci{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
        ci.size = size;
        ci.usage = usage;
        check(vkCreateBuffer(device, &ci, nullptr, &handle), "vkCreateBuffer");
        VkMemoryRequirements req{};
        vkGetBufferMemoryRequirements(device, handle, &req);
        allocate(gpu, req, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
        check(vkBindBufferMemory(device, handle, memory, 0), "vkBindBufferMemory");
        check(vkMapMemory(device, memory, 0, VK_WHOLE_SIZE, 0, &mapped), "vkMapMemory");
        capacity = size;
    }
    template<typename T>
    void upload(const Device& gpu, const std::vector<T>& data, VkBufferUsageFlags usage) {
        const size_t size = data.size() * sizeof(T);
        reserve(gpu, size, usage);
        if (size) std::memcpy(mapped, data.data(), size);
    }
};

struct Image : Allocation {
    VkImage handle{};
    VkImageView view{};
    VkImageSubresourceRange range{};
    void clear() {
        if (view) vkDestroyImageView(device, view, nullptr);
        if (handle) vkDestroyImage(device, handle, nullptr);
        view = nullptr;
        handle = nullptr;
        release();
    }
    ~Image() { clear(); }
    void create(const Device& gpu, VkFormat format, uint32_t w, uint32_t h,
                VkImageUsageFlags usage, uint32_t textureLayers = 0) {
        clear();
        device = gpu.device;
        VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
        ci.imageType = VK_IMAGE_TYPE_2D;
        ci.format = format;
        ci.extent = {w,h,1};
        ci.mipLevels = 1;
        ci.arrayLayers = std::max(1u, textureLayers);
        ci.samples = VK_SAMPLE_COUNT_1_BIT;
        ci.usage = usage;
        check(vkCreateImage(device, &ci, nullptr, &handle), "vkCreateImage");
        VkMemoryRequirements req{};
        vkGetImageMemoryRequirements(device, handle, &req);
        allocate(gpu, req, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
        check(vkBindImageMemory(device, handle, memory, 0), "vkBindImageMemory");
        VkImageViewCreateInfo vi{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
        vi.image = handle;
        vi.viewType = textureLayers ? VK_IMAGE_VIEW_TYPE_2D_ARRAY : VK_IMAGE_VIEW_TYPE_2D;
        vi.format = format;
        range = {VkImageAspectFlags(format == VK_FORMAT_D32_SFLOAT ? VK_IMAGE_ASPECT_DEPTH_BIT : VK_IMAGE_ASPECT_COLOR_BIT),
                 0, 1, 0, ci.arrayLayers};
        vi.subresourceRange = range;
        check(vkCreateImageView(device, &vi, nullptr, &view), "vkCreateImageView");
    }
    void transition(VkCommandBuffer cmd, VkImageLayout oldLayout, VkImageLayout newLayout,
                    VkPipelineStageFlags src, VkPipelineStageFlags dst,
                    VkAccessFlags before, VkAccessFlags after) const {
        VkImageMemoryBarrier barrier{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
        barrier.image = handle;
        barrier.subresourceRange = range;
        barrier.srcQueueFamilyIndex = barrier.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        barrier.oldLayout = oldLayout;
        barrier.newLayout = newLayout;
        barrier.srcAccessMask = before;
        barrier.dstAccessMask = after;
        vkCmdPipelineBarrier(cmd, src, dst, 0, 0, nullptr, 0, nullptr, 1, &barrier);
    }
};

constexpr VkFormat targetFormats[] = { VK_FORMAT_R16G16B16A16_SFLOAT, VK_FORMAT_R32_SFLOAT,
                                 VK_FORMAT_R16G16B16A16_SFLOAT, VK_FORMAT_R32_UINT,
                                 VK_FORMAT_R8G8B8A8_UNORM };
constexpr size_t planeSize[] = {8, 4, 8, 4, 4};
}

