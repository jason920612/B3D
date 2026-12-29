#pragma once
#include "api.hpp"
#include <windows.h>
#include <d3d12.h>
#include <d3d12sdklayers.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <format>
#include <mutex>
#include <chrono>
#include <cstring>

namespace b3d::render::dx {
using Microsoft::WRL::ComPtr;
using Resource = ComPtr<ID3D12Resource>;
using Clock = std::chrono::steady_clock;
inline double elapsed(Clock::time_point start) {
    return std::chrono::duration<double, std::milli>(Clock::now()-start).count();
}
inline constexpr DXGI_FORMAT formats[] = {
    DXGI_FORMAT_R16G16B16A16_FLOAT, DXGI_FORMAT_R32_FLOAT, DXGI_FORMAT_R16G16B16A16_FLOAT,
    DXGI_FORMAT_R32_UINT, DXGI_FORMAT_R8G8B8A8_UNORM, DXGI_FORMAT_D32_FLOAT, DXGI_FORMAT_R8G8B8A8_UNORM_SRGB
};
inline constexpr const char* format_names[] = {
    "scene_linear", "depth_m", "normal_world", "instance_id", "color", "D32_FLOAT", "texture_srgb"
};

inline std::string hexhr(HRESULT hr) { return std::format("0x{:08X}", UINT(hr)); }
inline std::string adapter_id(const DXGI_ADAPTER_DESC1& desc) {
    return std::format("d3d12-{:08x}{:08x}", UINT(desc.AdapterLuid.HighPart),desc.AdapterLuid.LowPart);
}
inline J identify(IDXGIAdapter1* adapter, const DXGI_ADAPTER_DESC1& desc) {
    char name[512]{};
    WideCharToMultiByte(CP_UTF8,0,desc.Description,-1,name,sizeof name,nullptr,nullptr);
    LARGE_INTEGER ver{};
    J driver = nullptr;
    if (SUCCEEDED(adapter->CheckInterfaceSupport(__uuidof(IDXGIDevice),&ver)))
        driver=std::format("{}.{}.{}.{}",HIWORD(ver.HighPart),LOWORD(ver.HighPart),HIWORD(ver.LowPart),LOWORD(ver.LowPart));
    return {{"backend","d3d12"},{"api","D3D12"},{"adapter_id",adapter_id(desc)},{"name",name},
            {"vendor_id",desc.VendorId},{"device_id",desc.DeviceId},{"driver",driver},{"available",false},
            {"dedicated_bytes",desc.DedicatedVideoMemory},{"software",bool(desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE)}};
}
inline ComPtr<IDXGIFactory4> factory() {
    ComPtr<IDXGIFactory4> f;
    HRESULT hr=CreateDXGIFactory2(0,IID_PPV_ARGS(&f));
    if (FAILED(hr)) throw Error("CAPABILITY_UNAVAILABLE","DXGI factory unavailable",{{"hresult",hexhr(hr)}});
    return f;
}
inline void configure_debug() {
    // Enabling the layer after creating a live device removes that device.
    ComPtr<ID3D12Debug> layer;
    HRESULT hr=D3D12GetDebugInterface(IID_PPV_ARGS(&layer));
    if (FAILED(hr))
        throw Error("CAPABILITY_UNAVAILABLE","D3D12 debug layer unavailable",
                    {{"reason","debug_layer_unavailable"},{"hresult",hexhr(hr)},{"component","Windows Graphics Tools"}});
    layer->EnableDebugLayer();
    ComPtr<ID3D12DeviceRemovedExtendedDataSettings> dred;
    if (SUCCEEDED(D3D12GetDebugInterface(IID_PPV_ARGS(&dred)))) {
        dred->SetAutoBreadcrumbsEnablement(D3D12_DRED_ENABLEMENT_FORCED_ON);
        dred->SetPageFaultEnablement(D3D12_DRED_ENABLEMENT_FORCED_ON);
    }
}
inline std::mutex init_mutex;
inline bool debug_enabled=false;
inline unsigned live_devices=0;

// Keep the debug-layer guard alive until all device references have been released.
struct Registration {
    bool registered=false;
    ~Registration() {
        if (registered) {
            std::lock_guard lock(init_mutex);
            --live_devices;
        }
    }
};
// 呼叫端持有 init_mutex，避免在另一組裝置仍存活時首次啟用偵錯層。
inline void ensure_debug(bool requested) {
    if (requested && !debug_enabled) {
        if (live_devices) throw Error("CAPABILITY_UNAVAILABLE","Debug layer must be enabled before device creation");
        configure_debug();
        debug_enabled=true;
    }
}
struct Context {
    J data;
    ComPtr<ID3D12Device> device;
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12InfoQueue> messages;
    UINT64 frequency{},serial{};
    const char* stage="device";
    bool lost=false;

    void check(HRESULT hr, const char* op) {
        if (SUCCEEDED(hr) && !lost) return;
        HRESULT removal=device ? device->GetDeviceRemovedReason() : S_OK;
        J detail={{"hresult",hexhr(hr)},{"last_pass",stage},{"submission",serial},
                  {"adapter_id",data.at("adapter_id")},{"driver",data.at("driver")},
                  {"generation",data.at("generation")}};
        if (lost || FAILED(removal) || hr==DXGI_ERROR_DEVICE_REMOVED || hr==DXGI_ERROR_DEVICE_RESET || hr==DXGI_ERROR_DEVICE_HUNG) {
            lost=true;
            detail["reason"]="device_lost";
            detail["removal_reason"]=hexhr(removal);
            ComPtr<ID3D12DeviceRemovedExtendedData> dred;
            if (device && SUCCEEDED(device.As(&dred))) {
                D3D12_DRED_AUTO_BREADCRUMBS_OUTPUT crumbs{};
                if (SUCCEEDED(dred->GetAutoBreadcrumbsOutput(&crumbs)))
                    for (auto p=crumbs.pHeadAutoBreadcrumbNode;p;p=p->pNext)
                        detail["breadcrumbs"].push_back({{"total",p->BreadcrumbCount},{"completed",p->pLastBreadcrumbValue?*p->pLastBreadcrumbValue:0}});
                D3D12_DRED_PAGE_FAULT_OUTPUT fault{};
                if (SUCCEEDED(dred->GetPageFaultAllocationOutput(&fault))) detail["page_fault_va"]=fault.PageFaultVA;
            }
            throw Error("WORKER_LOST",op,detail);
        }
        if (hr==HRESULT_FROM_WIN32(WAIT_TIMEOUT)) throw Error("WAIT_TIMEOUT",op,detail);
        if (hr==E_OUTOFMEMORY) throw Error("RESOURCE_EXHAUSTED",op,detail);
        throw Error(device && queue ? "INTERNAL_ERROR":"CAPABILITY_UNAVAILABLE",op,detail);
    }
    void diagnostics() {
        if (device) check(device->GetDeviceRemovedReason(),"GetDeviceRemovedReason");
        if (!messages) return;
        // 同一張卡的不同視窗可能共用裝置與偵錯訊息佇列。
        static std::mutex drain;
        std::lock_guard lock(drain);
        auto n=messages->GetNumStoredMessages();
        J errors=J::array();
        for (UINT64 i=0;i<n;++i) {
            SIZE_T size=0;
            check(messages->GetMessage(i,nullptr,&size),"GetMessage size");
            std::vector<BYTE> raw(size);
            auto p=reinterpret_cast<D3D12_MESSAGE*>(raw.data());
            check(messages->GetMessage(i,p,&size),"GetMessage");
            if (p->Severity<=D3D12_MESSAGE_SEVERITY_ERROR)
                errors.push_back({{"id",p->ID},{"message",p->pDescription}});
        }
        if (n) messages->ClearStoredMessages();
        if (!errors.empty()) throw Error("INTERNAL_ERROR","D3D12 validation failed",{{"errors",errors}});
    }
    void initialize(IDXGIAdapter1* adapter,J description,const Config& cfg) {
        data=std::move(description);
        data["generation"]=cfg.generation;
        data["debug"]=cfg.debug;
        if (data.at("software").get<bool>()) throw Error("CAPABILITY_UNAVAILABLE","Software adapter");
        check(D3D12CreateDevice(adapter,D3D_FEATURE_LEVEL_12_0,IID_PPV_ARGS(&device)),"D3D12CreateDevice FL12_0");
        if (cfg.debug) check(device.As(&messages),"ID3D12InfoQueue");
        D3D12_FEATURE_DATA_SHADER_MODEL sm{D3D_SHADER_MODEL_6_0};
        check(device->CheckFeatureSupport(D3D12_FEATURE_SHADER_MODEL,&sm,sizeof sm),"Shader model");
        if (sm.HighestShaderModel<D3D_SHADER_MODEL_6_0) throw Error("CAPABILITY_UNAVAILABLE","SM 6.0 required");
        data["feature_level"]="12_0";
        data["shader_model"]="6.0";
        for (UINT i=0;i<std::size(formats);++i) {
            D3D12_FEATURE_DATA_FORMAT_SUPPORT fs{formats[i]};
            check(device->CheckFeatureSupport(D3D12_FEATURE_FORMAT_SUPPORT,&fs,sizeof fs),"Format support");
            auto use=i==6?D3D12_FORMAT_SUPPORT1_SHADER_SAMPLE:i==5?D3D12_FORMAT_SUPPORT1_DEPTH_STENCIL:D3D12_FORMAT_SUPPORT1_RENDER_TARGET;
            auto required=use|D3D12_FORMAT_SUPPORT1_TEXTURE2D;
            // D3D12 guarantees same-format copy for these single-sample textures.
            if ((fs.Support1&required)!=required) throw Error("CAPABILITY_UNAVAILABLE","Unsupported format",{{"plane",format_names[i]}});
            data["formats"][format_names[i]]={{"dxgi_format",UINT(fs.Format)},{"copy",true},
                {"usage",i==6?"sample":i==5?"depth_stencil":"render_target"}};
        }
        D3D12_COMMAND_QUEUE_DESC q{};
        check(device->CreateCommandQueue(&q,IID_PPV_ARGS(&queue)),"CreateCommandQueue");
        if (FAILED(queue->GetTimestampFrequency(&frequency))) frequency=0;
        data["timestamp_hz"]=frequency?J(frequency):J(nullptr);
        data["timestamp_valid_bits"]=frequency?64:0;
        data["queues"]=J::array({"direct"});
        data["max_dimension"]=D3D12_REQ_TEXTURE2D_U_OR_V_DIMENSION;
        data["max_width"]=D3D12_REQ_TEXTURE2D_U_OR_V_DIMENSION;
        data["max_height"]=D3D12_REQ_TEXTURE2D_U_OR_V_DIMENSION;
        data["max_array_layers"]=D3D12_REQ_TEXTURE2D_ARRAY_AXIS_DIMENSION;
        data["max_color_attachments"]=D3D12_SIMULTANEOUS_RENDER_TARGET_COUNT;
        data["window"]=true;
        data["offscreen"]=true;
        ComPtr<IDXGIAdapter3> a;
        DXGI_QUERY_VIDEO_MEMORY_INFO memory{};
        if (SUCCEEDED(adapter->QueryInterface(IID_PPV_ARGS(&a))) &&
            SUCCEEDED(a->QueryVideoMemoryInfo(0,DXGI_MEMORY_SEGMENT_GROUP_LOCAL,&memory))) {
            data["memory_budget_bytes"]=memory.Budget;
            data["memory_usage_bytes"]=memory.CurrentUsage;
        }
        data["available"]=true;
    }
};
}

