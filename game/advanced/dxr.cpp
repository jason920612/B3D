#include "module.hpp"

#ifndef B3D_ADVANCED_DXR
namespace b3d::advanced {
J hardware_query(const J&,const J&) {
    throw Error("CAPABILITY_UNAVAILABLE","Enable B3D_ADVANCED_DXR for hardware ray queries",
                {{"backend","dxr_1_1"},{"reason","not_built"}});
}
}
#else
#include "trace.hpp"
#include "render/dx_resources.hpp"
#include "m16_trace_dxil.h"
#include <algorithm>
#include <cmath>
#include <limits>
#include <map>

namespace b3d::advanced {
namespace {
namespace dx=render::dx;
using dx::ComPtr;
using dx::Resource;
using Point=std::array<float,3>;
struct ProbeRay { Point origin; float start; Point direction; float end; };
struct Candidate { UINT group,primitive,front; float t,u,v; };
static_assert(sizeof(ProbeRay)==32&&sizeof(Candidate)==24&&sizeof(Point)==12);

float narrow(double x) {
    if(!std::isfinite(x)||std::abs(x)>std::numeric_limits<float>::max())
        throw Error("INVALID_ARGUMENT","DXR coordinate exceeds binary32 range");
    return float(x);
}
Point local(V position,V origin) {
    Point result;
    for(int i=0;i<3;i++) result[i]=narrow(position[i]-origin[i]);
    return result;
}
ProbeRay pack(const J& ray,V origin) {
    ProbeRay r{};
    r.origin=local(ray.at("origin").get<V>(),origin);
    V d=ray.at("direction").get<V>();
    double len=std::hypot(d[0],d[1],d[2]);
    double start=ray.value("t_min_m",0.),end=ray.at("t_max_m");
    if(!(len>0&&std::isfinite(len)&&start>=0&&end>start))
        throw Error("INVALID_ARGUMENT","Invalid DXR segment");
    for(int i=0;i<3;i++) r.direction[i]=narrow(d[i]/len);
    // 只放寬候選遍歷的邊界，精算仍在原始開閉區間內進行。
    double margin=32*std::numeric_limits<float>::epsilon()*std::max(1.,end);
    r.start=narrow(std::max(0.,start-margin));
    r.end=narrow(end+margin);
    return r;
}
struct Mesh {
    std::string name;
    std::vector<size_t> sources;
    Resource acceleration;
};
class Query : private dx::Registration, private dx::Resources {
    ComPtr<ID3D12Device5> gpu;
    ComPtr<ID3D12GraphicsCommandList4> commands;
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<ID3D12Fence> fence;
    ComPtr<ID3D12QueryHeap> timestamps;
    Resource ray_buffer,output,readback,world,scratch;
    std::vector<Mesh> meshes;
    UINT64 bytes=0;
    J report;

    void select(const J& settings) {
        std::lock_guard guard(dx::init_mutex);
        render::Config config;
        config.debug=settings.value("debug",false);
        config.adapter_id=settings.value("adapter_id","");
        dx::ensure_debug(config.debug);
        auto factory=dx::factory();
        J unavailable=J::array();
        for(UINT i=0;;i++) {
            ComPtr<IDXGIAdapter1> adapter;
            auto hr=factory->EnumAdapters1(i,&adapter);
            if(hr==DXGI_ERROR_NOT_FOUND)
                throw Error("CAPABILITY_UNAVAILABLE","Hardware DXR 1.1 and SM 6.5 required",
                    {{"adapter_id",config.adapter_id},{"rejected",unavailable}});
            if(FAILED(hr)) throw Error("EXECUTION_FAILED","DXGI enumeration failed",{{"hresult",dx::hexhr(hr)}});
            DXGI_ADAPTER_DESC1 desc{};
            if(FAILED(adapter->GetDesc1(&desc))) continue;
            if(!config.adapter_id.empty()&&dx::adapter_id(desc)!=config.adapter_id) continue;
            try {
                initialize(adapter.Get(),dx::identify(adapter.Get(),desc),config);
                D3D12_FEATURE_DATA_SHADER_MODEL sm{D3D_SHADER_MODEL_6_5};
                D3D12_FEATURE_DATA_D3D12_OPTIONS5 options{};
                if(FAILED(device->CheckFeatureSupport(D3D12_FEATURE_SHADER_MODEL,&sm,sizeof(sm)))||
                   sm.HighestShaderModel<D3D_SHADER_MODEL_6_5||
                   FAILED(device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS5,&options,sizeof(options)))||
                   options.RaytracingTier<D3D12_RAYTRACING_TIER_1_1||FAILED(device.As(&gpu)))
                    throw Error("CAPABILITY_UNAVAILABLE","RayQuery unsupported");
                break;
            } catch(const Error& e) {
                if(e.code!="CAPABILITY_UNAVAILABLE") throw;
                unavailable.push_back({{"adapter_id",dx::adapter_id(desc)},{"reason",e.what()}});
                messages.Reset();gpu.Reset();queue.Reset();device.Reset();
            }
        }
        registered=true;
        ++dx::live_devices;
        report={{"adapter_id",data.at("adapter_id")},{"driver",data.at("driver")},{"name",data.at("name")},
                {"shader_model","6.5"},{"tier","1.1"},{"debug",config.debug},{"dispatches",0},
                {"shader_digest",sha256(std::string_view(reinterpret_cast<const char*>(m16_trace_dxil),sizeof(m16_trace_dxil)))}};
    }
    void prepare() {
        stage="dxr_pipeline";
        D3D12_ROOT_PARAMETER parameters[4]{};
        for(UINT i=0;i<3;i++) {
            parameters[i].ParameterType=i==2?D3D12_ROOT_PARAMETER_TYPE_UAV:D3D12_ROOT_PARAMETER_TYPE_SRV;
            parameters[i].Descriptor={i%2,0};
        }
        parameters[3].ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
        parameters[3].Constants={0,0,2};
        D3D12_ROOT_SIGNATURE_DESC desc{4,parameters};
        ComPtr<ID3DBlob> binary;
        check(D3D12SerializeRootSignature(&desc,D3D_ROOT_SIGNATURE_VERSION_1,&binary,nullptr),"DXR signature");
        check(device->CreateRootSignature(0,binary->GetBufferPointer(),binary->GetBufferSize(),IID_PPV_ARGS(&root)),"DXR root");
        D3D12_COMPUTE_PIPELINE_STATE_DESC compute{};
        compute.pRootSignature=root.Get();
        compute.CS={m16_trace_dxil,sizeof(m16_trace_dxil)};
        check(device->CreateComputePipelineState(&compute,IID_PPV_ARGS(&state)),"DXR pipeline");
        check(device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&allocator)),"DXR allocator");
        check(device->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,allocator.Get(),state.Get(),IID_PPV_ARGS(&list)),"DXR list");
        check(list.As(&commands),"DXR command list 4");
        check(device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)),"DXR fence");
        if(frequency) {
            D3D12_QUERY_HEAP_DESC q{D3D12_QUERY_HEAP_TYPE_TIMESTAMP,3};
            check(device->CreateQueryHeap(&q,IID_PPV_ARGS(&timestamps)),"DXR timestamps");
            buffer(times,24,true);
            list->EndQuery(timestamps.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);
        }
    }
    void writable(Resource& resource,UINT64 count,bool acceleration=false) {
        D3D12_RESOURCE_DESC desc{D3D12_RESOURCE_DIMENSION_BUFFER,0,count,1,1,1,DXGI_FORMAT_UNKNOWN,
                                 {1,0},D3D12_TEXTURE_LAYOUT_ROW_MAJOR,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS};
        create(resource,desc,D3D12_HEAP_TYPE_DEFAULT,acceleration?D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE:
               D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        bytes+=size(resource);
    }
    using Inputs=D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS;
    UINT64 allocate(const Inputs& inputs,Resource& dst) {
        D3D12_RAYTRACING_ACCELERATION_STRUCTURE_PREBUILD_INFO info{};
        gpu->GetRaytracingAccelerationStructurePrebuildInfo(&inputs,&info);
        if(!info.ResultDataMaxSizeInBytes) throw Error("CAPABILITY_UNAVAILABLE","DXR acceleration structure unavailable");
        writable(dst,info.ResultDataMaxSizeInBytes,true);
        return info.ScratchDataSizeInBytes;
    }
    void build(const Inputs& inputs,const Resource& dst) {
        D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_DESC desc{};
        desc.Inputs=inputs;
        desc.DestAccelerationStructureData=dst->GetGPUVirtualAddress();
        desc.ScratchAccelerationStructureData=scratch->GetGPUVirtualAddress();
        commands->BuildRaytracingAccelerationStructure(&desc,0,nullptr);
        // 跨底層建置重用 scratch，頂層與查詢需要前一份結構完成。
        D3D12_RESOURCE_BARRIER barrier{};
        barrier.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV;
        list->ResourceBarrier(1,&barrier);
    }
    void geometry(const J& triangles,V origin) {
        stage="dxr_build";
        std::map<std::string,size_t> groups;
        for(size_t i=0;i<triangles.size();i++) {
            auto& tri=triangles.at(i);
            auto name=tri.value("geometry_instance_id",tri.value("entity_id","mesh"));
            auto [it,added]=groups.try_emplace(name,groups.size());
            if(added) meshes.push_back({name,{},{}});
            meshes[it->second].sources.push_back(i);
        }
        if(meshes.size()>4096) throw Error("RESOURCE_EXHAUSTED","DXR comparison supports up to 4096 geometry instances");
        std::vector<Point> points;
        points.reserve(3*triangles.size());
        for(auto& mesh:meshes) for(auto i:mesh.sources) for(auto key:{"a","b","c"})
            points.push_back(local(triangles.at(i).at(key).get<V>(),origin));
        upload(verts,points.data(),sizeof(Point)*points.size());
        std::vector<D3D12_RAYTRACING_GEOMETRY_DESC> surfaces(meshes.size());
        std::vector<Inputs> inputs(meshes.size());
        std::vector<D3D12_RAYTRACING_INSTANCE_DESC> poses(meshes.size());
        auto cursor=verts->GetGPUVirtualAddress();
        UINT64 working=256;
        for(size_t i=0;i<meshes.size();i++) {
            auto& surface=surfaces[i];
            surface.Type=D3D12_RAYTRACING_GEOMETRY_TYPE_TRIANGLES;
            surface.Flags=D3D12_RAYTRACING_GEOMETRY_FLAG_NO_DUPLICATE_ANYHIT_INVOCATION;
            auto& triangles_desc=surface.Triangles;
            triangles_desc.VertexFormat=DXGI_FORMAT_R32G32B32_FLOAT;
            triangles_desc.VertexCount=UINT(meshes[i].sources.size()*3);
            triangles_desc.VertexBuffer={cursor,sizeof(Point)};
            cursor+=triangles_desc.VertexCount*sizeof(Point);
            auto& in=inputs[i];
            in.Type=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL;
            in.DescsLayout=D3D12_ELEMENTS_LAYOUT_ARRAY;
            in.NumDescs=1;in.pGeometryDescs=&surface;
            working=std::max(working,allocate(in,meshes[i].acceleration));
            auto& pose=poses[i];
            pose.Transform[0][0]=pose.Transform[1][1]=pose.Transform[2][2]=1;
            pose.InstanceID=UINT(i);
            pose.InstanceMask=255;
            // 保留 DXR 預設繞序，使 front_face 對應 dot(direction, cross(b-a,c-a)) < 0。
            pose.Flags=D3D12_RAYTRACING_INSTANCE_FLAG_NONE;
            pose.AccelerationStructure=meshes[i].acceleration->GetGPUVirtualAddress();
        }
        upload(instances,poses.data(),sizeof(poses[0])*poses.size());
        Inputs top{};
        top.Type=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL;
        top.DescsLayout=D3D12_ELEMENTS_LAYOUT_ARRAY;
        top.NumDescs=UINT(poses.size());
        top.InstanceDescs=instances->GetGPUVirtualAddress();
        working=std::max(working,allocate(top,world));
        writable(scratch,working);
        for(size_t i=0;i<meshes.size();i++) build(inputs[i],meshes[i].acceleration);
        build(top,world);
        report["blas_count"]=meshes.size();
        report["tlas_count"]=1;
    }
    void dispatch(const std::vector<ProbeRay>& rays,UINT capacity) {
        stage="dxr_traversal";
        upload(ray_buffer,rays.data(),sizeof(ProbeRay)*rays.size());
        UINT64 length=rays.size()*(capacity+1)*sizeof(Candidate);
        writable(output,length);
        buffer(readback,length,true);
        list->SetComputeRootSignature(root.Get());
        list->SetComputeRootShaderResourceView(0,world->GetGPUVirtualAddress());
        list->SetComputeRootShaderResourceView(1,ray_buffer->GetGPUVirtualAddress());
        list->SetComputeRootUnorderedAccessView(2,output->GetGPUVirtualAddress());
        list->SetComputeRoot32BitConstant(3,UINT(rays.size()),0);
        list->SetComputeRoot32BitConstant(3,capacity,1);
        if(timestamps) list->EndQuery(timestamps.Get(),D3D12_QUERY_TYPE_TIMESTAMP,1);
        list->Dispatch((UINT(rays.size())+63)/64,1,1);
        if(timestamps) {
            list->EndQuery(timestamps.Get(),D3D12_QUERY_TYPE_TIMESTAMP,2);
            list->ResolveQueryData(timestamps.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,3,times.Get(),0);
        }
        transition(output,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,D3D12_RESOURCE_STATE_COPY_SOURCE);
        list->CopyBufferRegion(readback.Get(),0,output.Get(),0,length);
        check(list->Close(),"DXR close");
        ID3D12CommandList* lists[]={list.Get()};
        queue->ExecuteCommandLists(1,lists);
        check(queue->Signal(fence.Get(),++serial),"DXR signal");
        check(fence->SetEventOnCompletion(serial,nullptr),"DXR fence wait");
        check(device->GetDeviceRemovedReason(),"DXR completion");
        diagnostics();
        report["dispatches"]=1;
        report["buffer_bytes"]=bytes+size(verts)+size(instances)+size(ray_buffer)+size(readback)+size(times);
        report["validation_errors"]=messages?J(0):J(nullptr);
        if(timestamps) {
            UINT64 stamps[3]{};
            void* mapped=nullptr;
            check(times->Map(0,nullptr,&mapped),"DXR times");
            std::memcpy(stamps,mapped,sizeof(stamps));
            D3D12_RANGE none{};
            times->Unmap(0,&none);
            report["build_gpu_ms"]=1000.*(stamps[1]-stamps[0])/frequency;
            report["traversal_gpu_ms"]=1000.*(stamps[2]-stamps[1])/frequency;
        }
    }
public:
    J run(const J& scene,const J& params) {
        auto& settings=scene.at("dxr");
        if(!settings.is_object()) throw Error("INVALID_ARGUMENT","scene.dxr must be an object");
        for(auto& [key,_]:settings.items())
            if(key!="adapter_id"&&key!="debug"&&key!="capacity"&&key!="origin_m")
                throw Error("INVALID_ARGUMENT","Unknown DXR option",{{"field",key}});
        auto& triangles=scene.at("triangles");
        auto& rays=params.at("rays");
        if(!triangles.is_array()||!rays.is_array()||rays.empty())
            throw Error("INVALID_ARGUMENT","DXR requires triangles and nonempty rays arrays");
        if(settings.contains("capacity")&&(!settings.at("capacity").is_number_integer()||
           settings.at("capacity")<1||settings.at("capacity")>4096))
            throw Error("INVALID_ARGUMENT","DXR capacity must be an integer between 1 and 4096");
        auto capacity=settings.value("capacity",128u);
        if(rays.size()>65536||triangles.size()>1048576||
           rays.size()*(capacity+1)*sizeof(Candidate)>64ull*1024*1024)
            throw Error("RESOURCE_EXHAUSTED","DXR comparison batch exceeds capacity");
        V origin=settings.value("origin_m",rays.at(0).at("origin").get<V>());
        std::vector<ProbeRay> inputs;
        for(auto& ray:rays) inputs.push_back(pack(ray,origin));
        select(settings);
        std::vector<Candidate> records;
        if(!triangles.empty()) {
            prepare();
            geometry(triangles,origin);
            dispatch(inputs,UINT(capacity));
            records.resize(rays.size()*(capacity+1));
            void* mapped=nullptr;
            check(readback->Map(0,nullptr,&mapped),"DXR candidate data");
            std::memcpy(records.data(),mapped,records.size()*sizeof(Candidate));
            D3D12_RANGE none{};
            readback->Unmap(0,&none);
        }
        J raw=J::array();
        for(size_t i=0;i<rays.size();i++) {
            size_t first=i*(capacity+1);
            UINT total=records.empty()?0:records.at(first).group;
            J candidates=J::array();
            for(UINT k=0;k<std::min(total,UINT(capacity));k++) {
                auto& c=records.at(first+1+k);
                if(c.group>=meshes.size()||c.primitive>=meshes[c.group].sources.size()||
                   !std::isfinite(c.t)||!std::isfinite(c.u)||!std::isfinite(c.v))
                    throw Error("EXECUTION_FAILED","Invalid DXR readback");
                auto& mesh=meshes[c.group];
                candidates.push_back({{"triangle_index",mesh.sources[c.primitive]},{"geometry_instance_id",mesh.name},
                    {"instance_index",c.group},{"primitive_index",c.primitive},{"front_face",bool(c.front)},
                    {"t_m",c.t},{"barycentric",{1.-c.u-c.v,c.u,c.v}}});
            }
            raw.push_back({{"origin_m",origin},{"ray_id",rays.at(i).value("ray_id",J(i))},
                           {"reported_count",total},{"overflow",total>UINT(capacity)},{"candidates",std::move(candidates)}});
        }
        J result=compare_hardware(scene,params,raw);
        report["capacity"]=capacity;
        report["ray_count"]=rays.size();
        report["triangle_count"]=triangles.size();
        result["hardware"]=std::move(report);
        result["raw"]=std::move(raw);
        result["backend"]="dxr_1_1_cpu_f64";
        return result;
    }
};
}
J hardware_query(const J& scene,const J& params) {
    return Query{}.run(scene,params);
}
}
#endif
