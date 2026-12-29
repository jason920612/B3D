#pragma once
#include "dx_resources.hpp"
#include "player_sun_dxil.h"
#include <map>
#include <set>

namespace b3d::render::dx {
// 每個玩家的裝置獨佔一份幾何快取。前幀 fence 已完成才可更新或釋放。
struct SunResources : Resources {
    using Inputs=D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS;
    ComPtr<ID3D12Device5> ray_device;
    ComPtr<ID3D12GraphicsCommandList4> rays;
    std::map<UINT,Resource> meshes;
    bool skinned_geometry=false;
    Resource poses,world,scratch;
    UINT64 sun_bytes=0;
    void require_sun() {
        D3D12_FEATURE_DATA_SHADER_MODEL sm{D3D_SHADER_MODEL_6_5};
        D3D12_FEATURE_DATA_D3D12_OPTIONS5 options{};
        if (FAILED(device->CheckFeatureSupport(D3D12_FEATURE_SHADER_MODEL,&sm,sizeof sm)) ||
            sm.HighestShaderModel<D3D_SHADER_MODEL_6_5 ||
            FAILED(device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS5,&options,sizeof options)) ||
            options.RaytracingTier<D3D12_RAYTRACING_TIER_1_1 || FAILED(device.As(&ray_device)))
            throw Error("CAPABILITY_UNAVAILABLE","Player sun shadows require DXR 1.1 and SM 6.5");
    }
    void writable(Resource& dest,UINT64 bytes,D3D12_RESOURCE_STATES initial) {
        if(dest && dest->GetDesc().Width>=bytes) return;
        D3D12_RESOURCE_DESC desc{D3D12_RESOURCE_DIMENSION_BUFFER,0,bytes,1,1,1,DXGI_FORMAT_UNKNOWN,
            {1,0},D3D12_TEXTURE_LAYOUT_ROW_MAJOR,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS};
        create(dest,desc,D3D12_HEAP_TYPE_DEFAULT,initial);
    }
    UINT64 allocate(const Inputs& in,Resource& dest) {
        D3D12_RAYTRACING_ACCELERATION_STRUCTURE_PREBUILD_INFO info{};
        ray_device->GetRaytracingAccelerationStructurePrebuildInfo(&in,&info);
        if(!info.ResultDataMaxSizeInBytes)
            throw Error("CAPABILITY_UNAVAILABLE","DXR sun acceleration structure unavailable");
        writable(dest,info.ResultDataMaxSizeInBytes,D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE);
        return info.ScratchDataSizeInBytes;
    }
    void build(const Inputs& in,const Resource& dest) {
        D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_DESC desc{};
        desc.Inputs=in;
        desc.DestAccelerationStructureData=dest->GetGPUVirtualAddress();
        desc.ScratchAccelerationStructureData=scratch->GetGPUVirtualAddress();
        rays->BuildRaytracingAccelerationStructure(&desc,0,nullptr);
        // 同一份 scratch 供各層建置，最末屏障保護後續像素著色。
        D3D12_RESOURCE_BARRIER barrier{};
        barrier.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV;
        list->ResourceBarrier(1,&barrier);
    }
    D3D12_GPU_VIRTUAL_ADDRESS sun_scene(const Scene& s,D3D12_GPU_VIRTUAL_ADDRESS skin=0) {
        stage="sun_acceleration";
        if(!rays) check(list.As(&rays),"DXR command list");
        // 綁定網格相同也不代表頂點姿勢相同。僅重用配置，同幀重新建置每份變形幾何。
        const bool dynamic=skin!=0;
        if(asset.empty() || asset!=s.asset_digest || skinned_geometry!=dynamic) meshes.clear();
        skinned_geometry=dynamic;
        std::set<UINT> built;
        std::vector<D3D12_RAYTRACING_INSTANCE_DESC> instances_rt;
        instances_rt.reserve(s.instances.size());
        std::vector<D3D12_RAYTRACING_GEOMETRY_DESC> geometry(s.draws.size());
        std::vector<std::pair<Inputs,Resource>> todo;
        UINT64 work=256,triangles=0,casters=0;
        for(size_t i=0;i<s.draws.size();++i) {
            const Draw& d=s.draws[i];
            if(!d.index_count || !d.instance_count) continue;
            auto& mesh=meshes[d.first_index];
            if(dynamic ? built.insert(d.first_index).second : !mesh) {
                auto& g=geometry[i];
                g.Type=D3D12_RAYTRACING_GEOMETRY_TYPE_TRIANGLES;
                auto& t=g.Triangles;
                t.VertexFormat=DXGI_FORMAT_R32G32B32_FLOAT;
                t.VertexBuffer={dynamic?skin:verts->GetGPUVirtualAddress(),sizeof(Vertex)};
                t.VertexCount=UINT(s.vertices.size());
                t.IndexFormat=DXGI_FORMAT_R32_UINT;
                t.IndexBuffer=indices->GetGPUVirtualAddress()+UINT64(d.first_index)*sizeof(UINT);
                t.IndexCount=d.index_count;
                Inputs bottom{};
                bottom.Type=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL;
                bottom.Flags=dynamic?D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PREFER_FAST_BUILD:
                                     D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PREFER_FAST_TRACE;
                bottom.NumDescs=1;
                bottom.pGeometryDescs=&g;
                work=std::max(work,allocate(bottom,mesh));
                todo.emplace_back(bottom,mesh);
            }
            for(UINT j=0;j<d.instance_count;++j) {
                auto& obj=s.instances.at(size_t(d.first_instance)+j);
                if(obj.id>0xffffffu)
                    throw Error("RESOURCE_EXHAUSTED","DXR instance ID exceeds 24 bits");
                auto& pose=instances_rt.emplace_back();
                std::memcpy(pose.Transform,obj.model,sizeof pose.Transform);
                pose.InstanceID=obj.id;
                pose.InstanceMask=obj.no_sun_cast?0:1;
                pose.AccelerationStructure=mesh->GetGPUVirtualAddress();
                if(pose.InstanceMask) {
                    ++casters;
                    triangles+=d.index_count/3;
                }
            }
        }
        if(instances_rt.empty()) return 0;
        upload(poses,instances_rt.data(),instances_rt.size()*sizeof(instances_rt[0]));
        Inputs top{};
        top.Type=D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL;
        top.NumDescs=UINT(instances_rt.size());
        top.InstanceDescs=poses->GetGPUVirtualAddress();
        work=std::max(work,allocate(top,world));
        writable(scratch,work,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        for(auto& [in,dest]:todo) build(in,dest);
        build(top,world);
        sun_bytes=size(poses)+size(world)+size(scratch);
        for(auto& [key,mesh]:meshes) sun_bytes+=size(mesh);
        data["sun_dxr"]={{"tier","1.1"},{"shader_model","6.5"},{"frames",serial+1},
            {"vertex_source",dynamic?"skin_gpu":"mesh"},
            {"pixel_shader_sha256",sun_shader_digest()},
            {"instances",instances_rt.size()},{"casters",casters},{"triangles",triangles},
            {"blas_count",meshes.size()},{"rebuilt_blas",todo.size()},{"bytes",sun_bytes}};
        return world->GetGPUVirtualAddress();
    }
    static const std::string& sun_shader_digest() {
        static const auto value=sha256(std::string_view(reinterpret_cast<const char*>(player_sun_dxil),sizeof player_sun_dxil));
        return value;
    }
};
}
