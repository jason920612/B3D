#pragma once
#include <algorithm>
#include <vector>

namespace b3d::render::vk {

// 一個訂閱一條呈現鏈。呼叫端在下一次 acquire 前先等待前一幀的提交 fence。
struct Wsi {
    VkSemaphore available{};
    VkSemaphore finished{};

    Wsi() = default;
    Wsi(const Wsi&) = delete;
    Wsi& operator=(const Wsi&) = delete;

    void init(VkInstance inst, VkPhysicalDevice gpu, VkDevice device, uint32_t family, HWND hwnd) {
        instance = inst;
        physical = gpu;
        dev = device;
        window = hwnd;
        VkWin32SurfaceCreateInfoKHR info{VK_STRUCTURE_TYPE_WIN32_SURFACE_CREATE_INFO_KHR};
        info.hinstance = reinterpret_cast<HINSTANCE>(GetWindowLongPtrW(hwnd, GWLP_HINSTANCE));
        info.hwnd = hwnd;
        check(vkCreateWin32SurfaceKHR(inst, &info, nullptr, &surface), "vkCreateWin32SurfaceKHR");
        VkBool32 supported{};
        check(vkGetPhysicalDeviceSurfaceSupportKHR(gpu, family, surface, &supported),
              "vkGetPhysicalDeviceSurfaceSupportKHR");
        if (!supported) check(VK_ERROR_FEATURE_NOT_PRESENT, "graphics queue cannot present");
        VkFormatProperties src{};
        vkGetPhysicalDeviceFormatProperties(gpu, VK_FORMAT_R8G8B8A8_UNORM, &src);
        if (!(src.optimalTilingFeatures & VK_FORMAT_FEATURE_BLIT_SRC_BIT))
            check(VK_ERROR_FORMAT_NOT_SUPPORTED, "RGBA8 blit source");
        VkSemaphoreCreateInfo sem{VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
        check(vkCreateSemaphore(dev, &sem, nullptr, &available), "vkCreateSemaphore(acquire)");
    }

    bool acquire(uint32_t w, uint32_t h, bool vsync) {
        if (!w || !h || IsIconic(window)) return false;
        if (!chain || stale || width != w || height != h || sync != vsync) {
            if (!rebuild(w, h, vsync)) return false;
        }
        const VkResult result = vkAcquireNextImageKHR(dev, chain, 5'000'000'000ULL,
                                                      available, VK_NULL_HANDLE, &index);
        if (result == VK_ERROR_OUT_OF_DATE_KHR) return mark_stale();
        if (result == VK_SUBOPTIMAL_KHR) stale = true;
        else check(result, "vkAcquireNextImageKHR");
        // 提交 fence 不能保證呈現端已經消費 semaphore。等同一張影像再取得後才重用。
        finished = ready[index];
        return true;
    }

    void record(VkCommandBuffer cmd, VkImage rgba8Unorm, uint32_t w, uint32_t h) const {
        VkImageMemoryBarrier barrier{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
        barrier.oldLayout = VK_IMAGE_LAYOUT_UNDEFINED;
        barrier.newLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
        barrier.srcQueueFamilyIndex = barrier.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        barrier.image = images[index];
        barrier.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
        barrier.dstAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
        vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT,
                             0, 0, nullptr, 0, nullptr, 1, &barrier);
        VkImageBlit region{};
        region.srcSubresource = region.dstSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
        region.srcOffsets[1] = {static_cast<int32_t>(w), static_cast<int32_t>(h), 1};
        region.dstOffsets[1] = {static_cast<int32_t>(extent.width), static_cast<int32_t>(extent.height), 1};
        vkCmdBlitImage(cmd, rgba8Unorm, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
                       images[index], VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &region, VK_FILTER_NEAREST);
        barrier.oldLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
        barrier.newLayout = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR;
        barrier.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
        barrier.dstAccessMask = 0;
        vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,
                             0, 0, nullptr, 0, nullptr, 1, &barrier);
    }

    bool present(VkQueue queue) {
        VkPresentInfoKHR info{VK_STRUCTURE_TYPE_PRESENT_INFO_KHR};
        info.waitSemaphoreCount = info.swapchainCount = 1;
        info.pWaitSemaphores = &finished;
        info.pSwapchains = &chain;
        info.pImageIndices = &index;
        const VkResult result = vkQueuePresentKHR(queue, &info);
        if (result == VK_ERROR_OUT_OF_DATE_KHR) return mark_stale();
        if (result == VK_SUBOPTIMAL_KHR) stale = true;
        else check(result, "vkQueuePresentKHR");
        return true;
    }

    ~Wsi() {
        if (chain) vkDeviceWaitIdle(dev);
        release_chain();
        if (available) vkDestroySemaphore(dev, available, nullptr);
        if (surface) vkDestroySurfaceKHR(instance, surface, nullptr);
    }

private:
    VkInstance instance{};
    VkPhysicalDevice physical{};
    VkDevice dev{};
    HWND window{};
    VkSurfaceKHR surface{};
    VkSwapchainKHR chain{};
    VkExtent2D extent{};
    std::vector<VkImage> images;
    std::vector<VkSemaphore> ready;
    uint32_t width{}, height{}, index{};
    bool sync{}, stale{};

    bool mark_stale() { stale = true; return false; }

    void release_chain() {
        for (auto sem : ready) if (sem) vkDestroySemaphore(dev, sem, nullptr);
        ready.clear();
        finished = VK_NULL_HANDLE;
        if (chain) vkDestroySwapchainKHR(dev, chain, nullptr);
        chain = VK_NULL_HANDLE;
    }

    VkFormat choose_format() const {
        uint32_t count{};
        check(vkGetPhysicalDeviceSurfaceFormatsKHR(physical, surface, &count, nullptr), "surface format count");
        std::vector<VkSurfaceFormatKHR> formats(count);
        check(vkGetPhysicalDeviceSurfaceFormatsKHR(physical, surface, &count, formats.data()), "surface formats");
        // 來源已經過 sRGB 傳遞曲線，目的格式須為 UNORM，避免重複編碼。
        for (const auto& f : formats) {
            if (f.colorSpace != VK_COLOR_SPACE_SRGB_NONLINEAR_KHR ||
                (f.format != VK_FORMAT_B8G8R8A8_UNORM && f.format != VK_FORMAT_R8G8B8A8_UNORM)) continue;
            VkFormatProperties properties{};
            vkGetPhysicalDeviceFormatProperties(physical, f.format, &properties);
            if (properties.optimalTilingFeatures & VK_FORMAT_FEATURE_BLIT_DST_BIT) return f.format;
        }
        check(VK_ERROR_FORMAT_NOT_SUPPORTED, "swapchain UNORM blit target");
        return VK_FORMAT_UNDEFINED;
    }

    VkPresentModeKHR choose_mode(bool vsync) const {
        if (vsync) return VK_PRESENT_MODE_FIFO_KHR;
        uint32_t count{};
        check(vkGetPhysicalDeviceSurfacePresentModesKHR(physical, surface, &count, nullptr), "present mode count");
        std::vector<VkPresentModeKHR> modes(count);
        check(vkGetPhysicalDeviceSurfacePresentModesKHR(physical, surface, &count, modes.data()), "present modes");
        if (std::find(modes.begin(), modes.end(), VK_PRESENT_MODE_IMMEDIATE_KHR) == modes.end())
            check(VK_ERROR_FEATURE_NOT_PRESENT, "immediate present");
        return VK_PRESENT_MODE_IMMEDIATE_KHR;
    }

    bool rebuild(uint32_t w, uint32_t h, bool vsync) {
        VkSurfaceCapabilitiesKHR caps{};
        check(vkGetPhysicalDeviceSurfaceCapabilitiesKHR(physical, surface, &caps), "surface capabilities");
        if (!(caps.supportedUsageFlags & VK_IMAGE_USAGE_TRANSFER_DST_BIT) ||
            !(caps.supportedCompositeAlpha & VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR))
            check(VK_ERROR_FEATURE_NOT_PRESENT, "opaque transfer destination swapchain");
        extent = caps.currentExtent;
        if (extent.width == UINT32_MAX) {
            extent.width = std::clamp(w, caps.minImageExtent.width, caps.maxImageExtent.width);
            extent.height = std::clamp(h, caps.minImageExtent.height, caps.maxImageExtent.height);
        }
        if (!extent.width || !extent.height) return mark_stale();
        VkSwapchainCreateInfoKHR info{VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR};
        info.surface = surface;
        info.minImageCount = std::max(2u, caps.minImageCount);
        if (caps.maxImageCount) info.minImageCount = std::min(info.minImageCount, caps.maxImageCount);
        info.imageFormat = choose_format();
        info.imageColorSpace = VK_COLOR_SPACE_SRGB_NONLINEAR_KHR;
        info.imageExtent = extent;
        info.imageArrayLayers = 1;
        info.imageUsage = VK_IMAGE_USAGE_TRANSFER_DST_BIT;
        info.imageSharingMode = VK_SHARING_MODE_EXCLUSIVE;
        info.preTransform = caps.currentTransform;
        info.compositeAlpha = VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR;
        info.presentMode = choose_mode(vsync);
        info.clipped = VK_TRUE;
        info.oldSwapchain = chain;
        if (chain) check(vkDeviceWaitIdle(dev), "resize wait");
        VkSwapchainKHR next{};
        const VkResult result = vkCreateSwapchainKHR(dev, &info, nullptr, &next);
        release_chain();
        if (result == VK_ERROR_OUT_OF_DATE_KHR) return mark_stale();
        check(result, "vkCreateSwapchainKHR");
        chain = next;
        uint32_t count{};
        check(vkGetSwapchainImagesKHR(dev, chain, &count, nullptr), "swapchain image count");
        images.resize(count);
        check(vkGetSwapchainImagesKHR(dev, chain, &count, images.data()), "swapchain images");
        ready.resize(count);
        VkSemaphoreCreateInfo sem{VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
        for (auto& signal : ready)
            check(vkCreateSemaphore(dev, &sem, nullptr, &signal), "vkCreateSemaphore(present)");
        width = w;
        height = h;
        sync = vsync;
        stale = false;
        return true;
    }
};
}
