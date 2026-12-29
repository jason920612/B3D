#pragma once
#include <algorithm>
#include <atomic>
#include <bit>
#include <cstdio>
#include <cstring>
#include <format>

namespace b3d::render::vk {
void check(VkResult, const char*);

template<class T, class Query>
std::vector<T> enumerate(Query query, const char* where) {
    for (;;) {
        uint32_t count{};
        check(query(&count, static_cast<T*>(nullptr)), where);
        if (!count) return {};
        std::vector<T> values(count);
        const auto status = query(&count, values.data());
        if (status == VK_INCOMPLETE) continue;
        check(status, where);
        values.resize(count);
        return values;
    }
}

inline bool extension(const std::vector<VkExtensionProperties>& list, const char* name) {
    return std::ranges::any_of(list, [name](const auto& e) { return !std::strcmp(e.extensionName, name); });
}

struct Adapter {
    VkPhysicalDevice handle{};
    uint32_t graphics=UINT32_MAX, present=UINT32_MAX;
    J info;
};

inline Adapter inspectAdapter(VkPhysicalDevice gpu, bool wsi, bool allowSoftware=false) {
    Adapter result{gpu};
    VkPhysicalDeviceIDProperties id{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ID_PROPERTIES};
    VkPhysicalDeviceDriverProperties driver{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRIVER_PROPERTIES};
    VkPhysicalDeviceProperties2 props{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};
    auto& p = props.properties;
    vkGetPhysicalDeviceProperties(gpu, &p);
    if (p.apiVersion >= VK_API_VERSION_1_1) {
        props.pNext = &id;
        if (p.apiVersion >= VK_API_VERSION_1_2) id.pNext = &driver;
        vkGetPhysicalDeviceProperties2(gpu, &props);
    }
    std::string key = "vk-";
    for (auto b : id.deviceUUID) key += std::format("{:02x}", b);
    const auto& limit = p.limits;
    const auto w = std::min({limit.maxImageDimension2D,limit.maxFramebufferWidth,limit.maxViewportDimensions[0]});
    const auto h = std::min({limit.maxImageDimension2D,limit.maxFramebufferHeight,limit.maxViewportDimensions[1]});
    J& info = result.info;
    info = {{"backend","vulkan"},{"adapter_id",key},{"name",p.deviceName},
            {"api",std::format("{}.{}.{}",VK_API_VERSION_MAJOR(p.apiVersion),
                VK_API_VERSION_MINOR(p.apiVersion),VK_API_VERSION_PATCH(p.apiVersion))},
            {"driver",driver.driverName},{"driver_info",driver.driverInfo},{"driver_version",p.driverVersion},
            {"vendor_id",p.vendorID},{"device_id",p.deviceID},{"device_type",p.deviceType},
            {"max_width",w},{"max_height",h},{"max_dimension",std::min(w,h)},
            {"max_color_attachments",limit.maxColorAttachments},{"max_array_layers",limit.maxImageArrayLayers},
            {"queues",J::array()},{"formats",J::object()},{"reasons",J::array()}};
    auto& reasons = info["reasons"];
    if (p.apiVersion < VK_API_VERSION_1_3) reasons.push_back("requires_vulkan_1_3");
    info["software_adapter"] = p.deviceType == VK_PHYSICAL_DEVICE_TYPE_CPU;
    if (!allowSoftware && p.deviceType == VK_PHYSICAL_DEVICE_TYPE_CPU) reasons.push_back("software_adapter");
    if (limit.maxColorAttachments < 5) reasons.push_back("requires_five_color_attachments");
    VkPhysicalDeviceVulkan13Features f13{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES};
    if (p.apiVersion >= VK_API_VERSION_1_3) {
        VkPhysicalDeviceFeatures2 features{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2,&f13};
        vkGetPhysicalDeviceFeatures2(gpu, &features);
        if (!f13.dynamicRendering) reasons.push_back("dynamic_rendering");
        if (!f13.synchronization2) reasons.push_back("synchronization2");
        if (!f13.maintenance4) reasons.push_back("maintenance4");
    }
    info["features"] = {{"dynamic_rendering",bool(f13.dynamicRendering)},
        {"synchronization2",bool(f13.synchronization2)},{"maintenance4",bool(f13.maintenance4)}};

    const auto extensions = enumerate<VkExtensionProperties>([gpu](auto n, auto dst) {
        return vkEnumerateDeviceExtensionProperties(gpu, nullptr, n, dst);
    }, "vkEnumerateDeviceExtensionProperties");
    wsi &= extension(extensions, VK_KHR_SWAPCHAIN_EXTENSION_NAME);
    uint32_t count{};
    vkGetPhysicalDeviceQueueFamilyProperties(gpu, &count, nullptr);
    std::vector<VkQueueFamilyProperties> queues(count);
    vkGetPhysicalDeviceQueueFamilyProperties(gpu, &count, queues.data());
    for (uint32_t i=0; i<count; ++i) {
        const auto& q = queues[i];
        bool graphics = q.queueFlags & VK_QUEUE_GRAPHICS_BIT;
        bool compute = q.queueFlags & VK_QUEUE_COMPUTE_BIT;
#ifdef _WIN32
        bool present = wsi && vkGetPhysicalDeviceWin32PresentationSupportKHR(gpu, i);
#else
        bool present = false;
#endif
        if (graphics && result.graphics==UINT32_MAX) result.graphics=i;
        if (graphics && present && result.present==UINT32_MAX) result.present=i;
        info["queues"].push_back({{"family",i},{"count",q.queueCount},{"graphics",graphics},
            {"compute",compute},{"transfer",graphics||compute||(q.queueFlags & VK_QUEUE_TRANSFER_BIT)},
            {"present",present},{"timestamp_valid_bits",q.timestampValidBits}});
    }
    if (result.graphics==UINT32_MAX) reasons.push_back("graphics_queue");
    auto bits = result.graphics==UINT32_MAX ? 0u : queues[result.graphics].timestampValidBits;
    info["timestamp_valid_bits"] = bits;
    info["timestamp_period_ns"] = bits ? J(limit.timestampPeriod) : J(nullptr);

    const auto format = [&](const char* name, VkFormat type, VkFormatFeatureFlags required) {
        VkFormatProperties properties{};
        vkGetPhysicalDeviceFormatProperties(gpu,type,&properties);
        auto flags = properties.optimalTilingFeatures;
        bool supported = (flags & required)==required;
        info["formats"][name] = {{"supported",supported},
            {"color_attachment",bool(flags & VK_FORMAT_FEATURE_COLOR_ATTACHMENT_BIT)},
            {"depth_attachment",bool(flags & VK_FORMAT_FEATURE_DEPTH_STENCIL_ATTACHMENT_BIT)},
            {"sampled",bool(flags & VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT)},
            {"linear_filter",bool(flags & VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT)},
            {"transfer_src",bool(flags & VK_FORMAT_FEATURE_TRANSFER_SRC_BIT)},
            {"transfer_dst",bool(flags & VK_FORMAT_FEATURE_TRANSFER_DST_BIT)},
            {"blit_src",bool(flags & VK_FORMAT_FEATURE_BLIT_SRC_BIT)}};
        if (!supported) reasons.push_back(name);
        return flags;
    };
    constexpr auto color = VK_FORMAT_FEATURE_COLOR_ATTACHMENT_BIT | VK_FORMAT_FEATURE_TRANSFER_SRC_BIT;
    format("D32_FLOAT",VK_FORMAT_D32_SFLOAT,VK_FORMAT_FEATURE_DEPTH_STENCIL_ATTACHMENT_BIT);
    format("RGBA16F",VK_FORMAT_R16G16B16A16_SFLOAT,color);
    format("R32F",VK_FORMAT_R32_SFLOAT,color);
    format("R32_UINT",VK_FORMAT_R32_UINT,color);
    const auto display = format("RGBA8",VK_FORMAT_R8G8B8A8_UNORM,color);
    format("RGBA8_SRGB",VK_FORMAT_R8G8B8A8_SRGB,VK_FORMAT_FEATURE_TRANSFER_DST_BIT |
           VK_FORMAT_FEATURE_SAMPLED_IMAGE_BIT | VK_FORMAT_FEATURE_SAMPLED_IMAGE_FILTER_LINEAR_BIT);
    const bool budget = p.apiVersion>=VK_API_VERSION_1_1 && extension(extensions,VK_EXT_MEMORY_BUDGET_EXTENSION_NAME);
    VkPhysicalDeviceMemoryBudgetPropertiesEXT stats{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MEMORY_BUDGET_PROPERTIES_EXT};
    VkPhysicalDeviceMemoryProperties2 memory{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_MEMORY_PROPERTIES_2};
    if (budget) {
        memory.pNext = &stats;
        vkGetPhysicalDeviceMemoryProperties2(gpu,&memory);
    } else vkGetPhysicalDeviceMemoryProperties(gpu,&memory.memoryProperties);
    uint64_t local=0, reserved=0, used=0;
    for (uint32_t i=0; i<memory.memoryProperties.memoryHeapCount; ++i) {
        auto heap = memory.memoryProperties.memoryHeaps[i];
        if (!(heap.flags & VK_MEMORY_HEAP_DEVICE_LOCAL_BIT)) continue;
        local += heap.size;
        reserved += stats.heapBudget[i];
        used += stats.heapUsage[i];
    }
    info["memory_local_bytes"] = local;
    info["memory_budget_bytes"] = budget ? J(reserved) : J(nullptr);
    info["memory_usage_bytes"] = budget ? J(used) : J(nullptr);
    info["available"] = info["offscreen"] = reasons.empty();
    info["window"] = reasons.empty() && result.present!=UINT32_MAX && (display & VK_FORMAT_FEATURE_BLIT_SRC_BIT);
    info["reason"] = reasons.empty() ? J(nullptr) : reasons.front();
    return result;
}

struct Device {
    VkInstance instance{};
    VkPhysicalDevice physical{};
    VkDevice device{};
    VkQueue queue{};
    uint32_t family{}, timestampBits{};
    float timestampPeriod{};
    J info;
    std::atomic_uint32_t validationErrors{};
    VkDebugUtilsMessengerEXT messenger{};
    PFN_vkDestroyDebugUtilsMessengerEXT destroyMessenger{};
    bool wsi{};

    Device() = default;
    Device(const Device&) = delete;
    Device& operator=(const Device&) = delete;
    ~Device() {
        if (device) vkDestroyDevice(device,nullptr);
        if (messenger) destroyMessenger(instance,messenger,nullptr);
        if (instance) vkDestroyInstance(instance,nullptr);
    }

    static VKAPI_ATTR VkBool32 VKAPI_CALL report(VkDebugUtilsMessageSeverityFlagBitsEXT,
            VkDebugUtilsMessageTypeFlagsEXT, const VkDebugUtilsMessengerCallbackDataEXT* message, void* user) {
        ++static_cast<Device*>(user)->validationErrors;
        std::fprintf(stderr,"[Vulkan validation] %s\n",message->pMessage);
        return VK_FALSE;
    }

    void createInstance(bool validation) {
        // 在第一次 delay-load 之前先檢查系統載入器。沒有 Vulkan 的主機仍可執行模擬。
#ifdef _WIN32
        static const auto loader = LoadLibraryExW(L"vulkan-1.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
        if (!loader) throw Error("CAPABILITY_UNAVAILABLE","Vulkan loader unavailable");
#endif
        const auto version = std::bit_cast<PFN_vkEnumerateInstanceVersion>(
            vkGetInstanceProcAddr(nullptr,"vkEnumerateInstanceVersion"));
        uint32_t api{};
        if (!version || version(&api)!=VK_SUCCESS || api<VK_API_VERSION_1_3)
            throw Error("CAPABILITY_UNAVAILABLE","Vulkan loader 1.3 required");
        const auto extensions = enumerate<VkExtensionProperties>([](auto n, auto dst) {
            return vkEnumerateInstanceExtensionProperties(nullptr,n,dst);
        }, "vkEnumerateInstanceExtensionProperties");
        std::vector<const char*> enabled;
#ifdef _WIN32
        wsi = extension(extensions,VK_KHR_SURFACE_EXTENSION_NAME)
           && extension(extensions,VK_KHR_WIN32_SURFACE_EXTENSION_NAME);
        if (wsi) enabled = {VK_KHR_SURFACE_EXTENSION_NAME,VK_KHR_WIN32_SURFACE_EXTENSION_NAME};
#endif
        VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
        app.pApplicationName = "B3D";
        app.apiVersion = VK_API_VERSION_1_3;
        VkInstanceCreateInfo ci{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
        ci.pApplicationInfo = &app;
        VkDebugUtilsMessengerCreateInfoEXT debug{VK_STRUCTURE_TYPE_DEBUG_UTILS_MESSENGER_CREATE_INFO_EXT};
        const char* layer = "VK_LAYER_KHRONOS_validation";
        if (validation) {
            auto layers = enumerate<VkLayerProperties>(vkEnumerateInstanceLayerProperties,
                "vkEnumerateInstanceLayerProperties");
            if (!extension(extensions,VK_EXT_DEBUG_UTILS_EXTENSION_NAME) ||
                !std::ranges::any_of(layers,[layer](const auto& l) { return !std::strcmp(l.layerName,layer); }))
                throw Error("CAPABILITY_UNAVAILABLE","Vulkan validation layer or debug utils unavailable");
            enabled.push_back(VK_EXT_DEBUG_UTILS_EXTENSION_NAME);
            ci.enabledLayerCount = 1;
            ci.ppEnabledLayerNames = &layer;
            debug.messageSeverity = VK_DEBUG_UTILS_MESSAGE_SEVERITY_ERROR_BIT_EXT;
            debug.messageType = VK_DEBUG_UTILS_MESSAGE_TYPE_GENERAL_BIT_EXT |
                VK_DEBUG_UTILS_MESSAGE_TYPE_VALIDATION_BIT_EXT | VK_DEBUG_UTILS_MESSAGE_TYPE_PERFORMANCE_BIT_EXT;
            debug.pfnUserCallback = report;
            debug.pUserData = this;
            ci.pNext = &debug;
        }
        ci.enabledExtensionCount = uint32_t(enabled.size());
        ci.ppEnabledExtensionNames = enabled.data();
        const auto status = vkCreateInstance(&ci,nullptr,&instance);
        if (status!=VK_SUCCESS)
            throw Error("CAPABILITY_UNAVAILABLE","vkCreateInstance failed",{{"vk_result",int(status)}});
        if (validation) {
            auto create = std::bit_cast<PFN_vkCreateDebugUtilsMessengerEXT>(
                vkGetInstanceProcAddr(instance,"vkCreateDebugUtilsMessengerEXT"));
            destroyMessenger = std::bit_cast<PFN_vkDestroyDebugUtilsMessengerEXT>(
                vkGetInstanceProcAddr(instance,"vkDestroyDebugUtilsMessengerEXT"));
            if (!create || !destroyMessenger) throw Error("CAPABILITY_UNAVAILABLE","VK_EXT_debug_utils");
            check(create(instance,&debug,nullptr,&messenger),"vkCreateDebugUtilsMessengerEXT");
        }
    }

    std::vector<VkPhysicalDevice> adapters() const {
        return enumerate<VkPhysicalDevice>([this](auto n, auto dst){
            return vkEnumeratePhysicalDevices(instance,n,dst);
        }, "vkEnumeratePhysicalDevices");
    }

    void init(const std::string& adapterId, bool window, bool validation=false, bool allowSoftware=false) {
        createInstance(validation);
        J excluded=J::array();
        auto devices=adapters();
        if (allowSoftware) {
            std::stable_partition(devices.begin(),devices.end(),[](auto gpu){
                VkPhysicalDeviceProperties properties{};
                vkGetPhysicalDeviceProperties(gpu,&properties);
                return properties.deviceType!=VK_PHYSICAL_DEVICE_TYPE_CPU;
            });
        }
        for (auto gpu : devices) {
            auto adapter=inspectAdapter(gpu,wsi,allowSoftware);
            if (!adapterId.empty() && adapter.info.at("adapter_id")!=adapterId) continue;
            if (!adapter.info.at(window?"window":"offscreen").get<bool>()) {
                excluded.push_back(std::move(adapter.info));
                continue;
            }
            info = std::move(adapter.info);
            physical = gpu;
            family = window ? adapter.present : adapter.graphics;
            break;
        }
        if (!physical) throw Error("CAPABILITY_UNAVAILABLE","No eligible Vulkan device",
            {{"adapter_id",adapterId},{"window",window},{"excluded",excluded}});
        const float priority = 1;
        VkDeviceQueueCreateInfo q{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
        q.queueFamilyIndex = family;
        q.queueCount = 1;
        q.pQueuePriorities = &priority;
        VkPhysicalDeviceVulkan13Features features{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES};
        features.dynamicRendering = VK_TRUE;
        features.synchronization2 = VK_TRUE;
        features.maintenance4 = VK_TRUE;
        VkDeviceCreateInfo ci{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,&features};
        ci.queueCreateInfoCount = 1;
        ci.pQueueCreateInfos = &q;
        const char* swapchain = VK_KHR_SWAPCHAIN_EXTENSION_NAME;
        if (window) {
            ci.enabledExtensionCount = 1;
            ci.ppEnabledExtensionNames = &swapchain;
        }
        check(vkCreateDevice(physical,&ci,nullptr,&device),"vkCreateDevice");
        vkGetDeviceQueue(device,family,0,&queue);
        VkPhysicalDeviceProperties p{};
        vkGetPhysicalDeviceProperties(physical,&p);
        timestampBits = info.at("queues").at(family).at("timestamp_valid_bits").get<uint32_t>();
        timestampPeriod = p.limits.timestampPeriod;
        info["timestamp_valid_bits"] = timestampBits;
        info["timestamp_period_ns"] = timestampBits ? J(timestampPeriod) : J(nullptr);
        info["queue_family"] = family;
        info["debug"] = validation;
    }
};
} // namespace b3d::render::vk

namespace b3d::render {
J probe_vulkan() {
    vk::Device probe;
    probe.createInstance(false);
    J result=J::array();
    for (auto gpu : probe.adapters()) result.push_back(vk::inspectAdapter(gpu,probe.wsi).info);
    return result;
}
}
