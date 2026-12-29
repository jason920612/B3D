#pragma once
#include "shading.hpp"
#include "render/dx_resources.hpp"
#include "cluster_dxil.h"

namespace b3d::lighting {
namespace dx=render::dx;
using dx::ComPtr;
class Clustered : private dx::Registration, private dx::Resources {
    using F4=std::array<float,4>;
    struct Sample {F4 pos,normal,geom,base,view; UINT shadowOffset;};
    struct Lamp {F4 pos,axis,color; int shadow;};
    struct Cluster {UINT start,count;};
    static_assert(sizeof(Sample)==84&&sizeof(Lamp)==52);
    static F4 pack4(V v,double w) {
        F4 f={float(v[0]),float(v[1]),float(v[2]),float(w)};
        for(auto x:f)if(!std::isfinite(x))throw Error("INVALID_ARGUMENT","Lighting input exceeds GPU float range");
        return f;
    }
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<ID3D12Fence> fence;
    ComPtr<ID3D12QueryHeap> queries;
    dx::Resource inputs[5],result,readback;
    std::vector<size_t> shadowed;
    std::vector<float> vis;
    std::vector<Sample> samples;
    std::vector<Cluster> ranges;
    std::vector<size_t> targetsBySample;
    lighting::Pipeline& pipe;
    UINT lampCount=0;
    uint64_t totalSamples=0,totalGroups=0,rejected=0,peakBytes=0,peakLights=0;
    double gpuMs=0;
    void setup(const std::string& requested,bool debug) {
        std::lock_guard lock(dx::init_mutex);
        dx::ensure_debug(debug);
        render::Config cfg;
        cfg.debug=debug;
        auto f=dx::factory();
        for(UINT i=0;;++i){
            ComPtr<IDXGIAdapter1> adapter;
            auto hr=f->EnumAdapters1(i,&adapter);
            if(hr==DXGI_ERROR_NOT_FOUND)throw Error("CAPABILITY_UNAVAILABLE","No compatible D3D12 lighting adapter",{{"adapter_id",requested}});
            check(hr,"EnumAdapters1");
            DXGI_ADAPTER_DESC1 d{};
            check(adapter->GetDesc1(&d),"GetDesc1");
            if(!requested.empty()&&dx::adapter_id(d)!=requested)continue;
            try {initialize(adapter.Get(),dx::identify(adapter.Get(),d),cfg); break;}
            catch(const Error& e){
                if(!requested.empty()||e.code!="CAPABILITY_UNAVAILABLE")throw;
                device.Reset();queue.Reset();
            }
        }
        registered=true;
        ++dx::live_devices;
        stage="cluster_pipeline";
        D3D12_ROOT_PARAMETER params[7]{};
        for(UINT i=0;i<6;++i){
            params[i].ParameterType=i<5?D3D12_ROOT_PARAMETER_TYPE_SRV:D3D12_ROOT_PARAMETER_TYPE_UAV;
            params[i].Descriptor={i%5,0};
        }
        params[6].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
        params[6].Constants={0,0,1};
        D3D12_ROOT_SIGNATURE_DESC desc{7,params};
        ComPtr<ID3DBlob> binary;
        check(D3D12SerializeRootSignature(&desc,D3D_ROOT_SIGNATURE_VERSION_1,&binary,nullptr),"Cluster signature");
        check(device->CreateRootSignature(0,binary->GetBufferPointer(),binary->GetBufferSize(),IID_PPV_ARGS(&root)),"Cluster root");
        D3D12_COMPUTE_PIPELINE_STATE_DESC cs{};
        cs.pRootSignature=root.Get();
        cs.CS={cluster_dxil,sizeof(cluster_dxil)};
        check(device->CreateComputePipelineState(&cs,IID_PPV_ARGS(&state)),"Cluster PSO");
        check(device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&allocator)),"Cluster allocator");
        check(device->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,allocator.Get(),state.Get(),IID_PPV_ARGS(&list)),"Cluster list");
        check(list->Close(),"Cluster close");
        check(device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)),"Cluster fence");
        if(frequency){
            D3D12_QUERY_HEAP_DESC q{D3D12_QUERY_HEAP_TYPE_TIMESTAMP,2};
            check(device->CreateQueryHeap(&q,IID_PPV_ARGS(&queries)),"Cluster timestamps");
            buffer(times,16,true);
        }
    }
    void dispatch(std::vector<Paint>& frame){
        if(samples.empty())return;
        stage="cluster_dispatch";
        upload(inputs[0],samples.data(),sizeof(Sample)*samples.size());
        upload(inputs[2],vis.data(),sizeof(float)*vis.size(),4);
        upload(inputs[3],ranges.data(),sizeof(Cluster)*ranges.size());
        auto bytes=samples.size()*sizeof(F4);
        buffer(readback,bytes,true);
        if(!result||result->GetDesc().Width<bytes){
            auto desc=readback->GetDesc();
            desc.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
            create(result,desc,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        }
        auto allocatedBytes=size(result)+size(readback)+size(times);
        for(auto& resource:inputs)allocatedBytes+=size(resource);
        peakBytes=std::max(peakBytes,allocatedBytes);
        check(allocator->Reset(),"Cluster allocator reset");
        check(list->Reset(allocator.Get(),state.Get()),"Cluster reset");
        list->SetComputeRootSignature(root.Get());
        for(UINT i=0;i<5;++i)list->SetComputeRootShaderResourceView(i,inputs[i]->GetGPUVirtualAddress());
        list->SetComputeRootUnorderedAccessView(5,result->GetGPUVirtualAddress());
        list->SetComputeRoot32BitConstant(6,lampCount,0);
        if(queries)list->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);
        list->Dispatch(UINT(ranges.size()),1,1);
        if(queries){
            list->EndQuery(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,1);
            list->ResolveQueryData(queries.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,2,times.Get(),0);
        }
        transition(result,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_COPY_SOURCE);
        list->CopyBufferRegion(readback.Get(),0,result.Get(),0,bytes);
        transition(result,D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        check(list->Close(),"Cluster submit");
        ID3D12CommandList* commands[]={list.Get()};
        queue->ExecuteCommandLists(1,commands);
        check(queue->Signal(fence.Get(),++serial),"Cluster signal");
        check(fence->SetEventOnCompletion(serial,nullptr),"Cluster wait");
        diagnostics();
        void* mapped=nullptr;
        D3D12_RANGE none{};
        if(queries){
            check(times->Map(0,nullptr,&mapped),"Read cluster timestamps");
            auto t=static_cast<const UINT64*>(mapped);
            gpuMs+=1000.*(t[1]-t[0])/frequency;
            times->Unmap(0,&none);
        }
        check(readback->Map(0,nullptr,&mapped),"Read cluster result");
        auto output=static_cast<const F4*>(mapped);
        for(auto range:ranges){
            auto kept=uint64_t(output[range.start][3]);
            rejected+=lampCount-kept;
            peakLights=std::max(peakLights,kept);
        }
        for(size_t i=0;i<samples.size();++i){
            auto& rgb=frame[targetsBySample[i]].value;
            for(int j=0;j<3;++j)rgb[j]+=output[i][j];
        }
        readback->Unmap(0,&none);
        totalSamples+=samples.size();totalGroups+=ranges.size();
        ranges.clear();samples.clear();vis.clear();targetsBySample.clear();
    }
public:
    Clustered(lighting::Pipeline& scene,const J& lights,const std::string& requested,bool debug):pipe(scene){
        setup(requested,debug);
        std::vector<Lamp> lamps;
        for(size_t i=0;i<pipe.lights.size();++i){
            auto& l=pipe.lights[i];
            if(l.kind=="sky"||l.area>0)continue;
            int shadow=-1;
            if(lights.at(i).value("shadow",true)){
                shadow=int(shadowed.size());shadowed.push_back(i);
            }
            int kind=l.kind=="directional"?0:l.kind=="point"?1:2;
            lamps.push_back({pack4(l.position-pipe.geo.eye,kind),pack4(l.axis,std::cos(l.outer*pi/180)),
                             pack4(l.color,std::cos(l.inner*pi/180)),shadow});
        }
        lampCount=UINT(lamps.size());
        upload(inputs[1],lamps.data(),sizeof(Lamp)*lamps.size(),sizeof(Lamp));
        auto& table=energy_table();
        upload(inputs[4],table.data(),sizeof(table));
    }
    J render_frame(int w,int h,std::vector<Paint>& frame,const std::function<void()>& cancel){
        frame.resize(size_t(w)*h);
        // 一格最多 64 個像素，透明層亦依前方透射率各自送入所屬的深度群。
        size_t limit=std::min<size_t>(32768,4194304/std::max<size_t>(1,shadowed.size()));
        for(int y=0;y<h;y+=8){
            cancel();
            for(int x=0;x<w;x+=8){
                std::map<int,std::vector<std::pair<size_t,Sample>>> bins;
                auto flush=[&]{
                    for(auto& [depth,bin]:bins){
                        for(size_t i=0;i<bin.size();++i){
                            if(i%64==0)ranges.push_back({UINT(samples.size()),0});
                            ++ranges.back().count;
                            targetsBySample.push_back(bin[i].first);
                            samples.push_back(bin[i].second);
                        }
                    }
                    bins.clear();
                };
                size_t pixel=0,queued=samples.size();
                lighting::Pipeline::Receiver collect=[&](const Layer& a,V wo,double weight){
                    if(!weight||!lampCount)return;
                    if(queued>=limit){
                        flush();dispatch(frame);queued=0;
                    }
                    ++queued;
                    const auto& m=a.material;
                    double f=(m.ior-1)/(m.ior+1);
                    Sample s={pack4(a.point-pipe.geo.eye,weight),pack4(a.normal,std::max(.002,m.roughness*m.roughness)),
                              pack4(a.geom,f*f),pack4(m.base_color,m.metallic),pack4(wo,0),UINT(vis.size())};
                    double depth=dot(a.point-pipe.geo.eye,pipe.geo.front);
                    for(auto i:shadowed)vis.push_back(float(pipe.atlas->visibility(i,a.point,a.geom,depth)));
                    bins[std::ilogb(a.hit.distance)].emplace_back(pixel,s);
                };
                for(int j=y;j<std::min(h,y+8);++j)for(int i=x;i<std::min(w,x+8);++i){
                    pixel=size_t(j)*w+i;
                    auto p=pipe.sample((i+.5)/w,(j+.5)/h,nullptr,&collect);
                    p.value=p.value+frame[pixel].value;
                    frame[pixel]=p;
                }
                flush();
            }
        }
        dispatch(frame);
        diagnostics();
        return {{"debug",bool(messages)},{"validation_errors",messages?J(0):J(nullptr)},
                {"adapter_id",data.at("adapter_id")},{"driver",data.at("driver")},{"name",data.at("name")},
                {"tile_px",8},{"depth_partition","floor_log2_m"},{"batch_limit",32},{"punctual_lights",lampCount},
                {"groups",totalGroups},{"samples",totalSamples},{"dispatches",serial},{"peak_group_lights",peakLights},
                {"culled_group_light_pairs",rejected},{"peak_buffer_bytes",peakBytes},{"dispatch_gpu_ms",queries?J(gpuMs):J(nullptr)},
                {"shader_digest",sha256(std::string(reinterpret_cast<const char*>(cluster_dxil),sizeof(cluster_dxil)))}};
    }
};
}
