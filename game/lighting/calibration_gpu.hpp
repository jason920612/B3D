#pragma once
#include "render/dx_resources.hpp"

namespace b3d::lighting {
namespace dx = render::dx;

// Common, synchronous calibration path. Kernels take two structured input buffers and return one.
class CalibrationGpu final : private dx::Registration, private dx::Resources {
    dx::ComPtr<ID3D12CommandAllocator> allocator;
    dx::ComPtr<ID3D12Fence> fence;
    dx::Resource inputs[2],result,readback;
    std::string digest;
public:
    CalibrationGpu(const void* code,size_t bytes,const std::string& requested,bool debug)
        : digest(sha256(std::string(static_cast<const char*>(code),bytes))) {
        {
            std::lock_guard lock(dx::init_mutex);
            dx::ensure_debug(debug);
            render::Config cfg;
            cfg.debug=debug;
            auto f=dx::factory();
            for(UINT i=0;;++i) {
                dx::ComPtr<IDXGIAdapter1> adapter;
                auto hr=f->EnumAdapters1(i,&adapter);
                if(hr==DXGI_ERROR_NOT_FOUND)
                    throw Error("CAPABILITY_UNAVAILABLE","No hardware D3D12 calibration adapter",{{"adapter_id",requested}});
                check(hr,"EnumAdapters1");
                DXGI_ADAPTER_DESC1 desc{};
                check(adapter->GetDesc1(&desc),"GetDesc1");
                if(!requested.empty() && dx::adapter_id(desc)!=requested)continue;
                try { initialize(adapter.Get(),dx::identify(adapter.Get(),desc),cfg); break; }
                catch(const Error& e) {
                    if(!requested.empty() || e.code!="CAPABILITY_UNAVAILABLE")throw;
                    messages.Reset();device.Reset();queue.Reset();
                }
            }
            registered=true;
            ++dx::live_devices;
        }
        stage="lighting_calibration";
        D3D12_ROOT_PARAMETER params[4]{};
        for(UINT i=0;i<3;++i) {
            params[i].ParameterType=i<2 ? D3D12_ROOT_PARAMETER_TYPE_SRV : D3D12_ROOT_PARAMETER_TYPE_UAV;
            params[i].Descriptor={i%2,0};
        }
        params[3].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
        params[3].Constants={0,0,4};
        D3D12_ROOT_SIGNATURE_DESC desc{4,params};
        dx::ComPtr<ID3DBlob> binary;
        check(D3D12SerializeRootSignature(&desc,D3D_ROOT_SIGNATURE_VERSION_1,&binary,nullptr),"Calibration signature");
        check(device->CreateRootSignature(0,binary->GetBufferPointer(),binary->GetBufferSize(),IID_PPV_ARGS(&root)),"Calibration root");
        D3D12_COMPUTE_PIPELINE_STATE_DESC cs{};
        cs.pRootSignature=root.Get();
        cs.CS={code,bytes};
        check(device->CreateComputePipelineState(&cs,IID_PPV_ARGS(&state)),"Calibration pipeline");
        check(device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&allocator)),"Calibration allocator");
        check(device->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,allocator.Get(),state.Get(),
                                        IID_PPV_ARGS(&list)),"Calibration list");
        check(list->Close(),"Initial close");
        check(device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)),"Calibration fence");
    }

    void dispatch(const void* t0,size_t n0,const void* t1,size_t n1,void* u0,size_t outputBytes,
                  UINT groups,std::array<UINT,4> words={}) {
        if(!t0||!t1||!n0||!n1||!u0||!outputBytes||!groups||groups>65535)
            throw Error("INVALID_ARGUMENT","Invalid calibration dispatch");
        upload(inputs[0],t0,n0);
        upload(inputs[1],t1,n1);
        buffer(readback,outputBytes,true);
        if(!result||result->GetDesc().Width<outputBytes) {
            auto desc=readback->GetDesc();
            desc.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
            create(result,desc,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        }
        check(allocator->Reset(),"Calibration reset");
        check(list->Reset(allocator.Get(),state.Get()),"Calibration list reset");
        list->SetComputeRootSignature(root.Get());
        for(UINT i=0;i<2;++i)list->SetComputeRootShaderResourceView(i,inputs[i]->GetGPUVirtualAddress());
        list->SetComputeRootUnorderedAccessView(2,result->GetGPUVirtualAddress());
        list->SetComputeRoot32BitConstants(3,4,words.data(),0);
        list->Dispatch(groups,1,1);
        transition(result,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_COPY_SOURCE);
        list->CopyBufferRegion(readback.Get(),0,result.Get(),0,outputBytes);
        transition(result,D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        check(list->Close(),"Calibration close");
        ID3D12CommandList* commands[]={list.Get()};
        queue->ExecuteCommandLists(1,commands);
        check(queue->Signal(fence.Get(),++serial),"Calibration signal");
        check(fence->SetEventOnCompletion(serial,nullptr),"Calibration wait");
        diagnostics();
        void* mapped=nullptr;
        check(readback->Map(0,nullptr,&mapped),"Calibration readback");
        std::memcpy(u0,mapped,outputBytes);
        D3D12_RANGE none{};
        readback->Unmap(0,&none);
    }

    J diagnostics_json() const {
        return {{"backend","d3d12"},{"software",data.at("software")},{"adapter_id",data.at("adapter_id")},
                {"name",data.at("name")},{"driver",data.at("driver")},{"dispatches",serial},
                {"shader_digest",digest},{"debug",bool(messages)},{"validation_errors",messages?J(0):J(nullptr)}};
    }
};
}
