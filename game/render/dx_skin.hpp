#pragma once
#include "dx_sun.hpp"
#if defined(B3D_RENDER) && defined(B3D_HAS_ANIMATION)
#include "m13_skin_dxil.h"

namespace b3d::render::dx {
// 裝置內的計算與繪製共用同一條直接佇列。舊幀 fence 完成後才重用這些資源。
struct SkinResources : SunResources {
    ComPtr<ID3D12RootSignature> skin_root;
    ComPtr<ID3D12PipelineState> skin_state;
    Resource skin_source, skin_vertices, skin_readback;

    void skin_pipeline() {
        if (skin_state) return;
        D3D12_ROOT_PARAMETER params[2]{};
        params[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_SRV;
        params[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV;
        D3D12_ROOT_SIGNATURE_DESC desc{2,params};
        ComPtr<ID3DBlob> binary;
        check(D3D12SerializeRootSignature(&desc,D3D_ROOT_SIGNATURE_VERSION_1,&binary,nullptr),
              "Serialize skin root signature");
        check(device->CreateRootSignature(0,binary->GetBufferPointer(),binary->GetBufferSize(),
                                         IID_PPV_ARGS(&skin_root)),"Create skin root signature");
        D3D12_COMPUTE_PIPELINE_STATE_DESC p{};
        p.pRootSignature=skin_root.Get();
        p.CS={m13_skin_dxil,sizeof m13_skin_dxil};
        check(device->CreateComputePipelineState(&p,IID_PPV_ARGS(&skin_state)),"Create skin pipeline");
    }

    void prepare_skin(const Scene& scene,bool read) {
        static_assert(sizeof(Vertex)==32 && offsetof(Vertex,position)==0);
        stage="skin";
        const auto count=scene.vertices.size();
        if (!count || count>64u*D3D12_CS_DISPATCH_MAX_THREAD_GROUPS_PER_DIMENSION ||
            scene.skin_rows.front()[0]!=float(count))
            throw Error("INVALID_ARGUMENT","Invalid skin vertex count");
        const UINT64 bytes=count*sizeof(Vertex);
        skin_pipeline();
        upload(skin_source,scene.skin_rows.data(),scene.skin_rows.size()*sizeof(scene.skin_rows.front()));
        writable(skin_vertices,bytes,D3D12_RESOURCE_STATE_COMMON);
        if (read) buffer(skin_readback,bytes,true);
    }

    void draw_skin(const Scene& scene,bool read,bool sun_dxr) {
        const auto count=scene.vertices.size();
        const UINT64 bytes=count*sizeof(Vertex);
        transition(skin_vertices,D3D12_RESOURCE_STATE_COMMON,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        list->SetPipelineState(skin_state.Get());
        list->SetComputeRootSignature(skin_root.Get());
        list->SetComputeRootShaderResourceView(0,skin_source->GetGPUVirtualAddress());
        list->SetComputeRootUnorderedAccessView(1,skin_vertices->GetGPUVirtualAddress());
        list->Dispatch(UINT((count+63)/64),1,1);

        // 計算、BLAS 建置、光柵及讀回都使用同一幀的 32 位元組頂點。
        auto access=D3D12_RESOURCE_STATE_VERTEX_AND_CONSTANT_BUFFER;
        if (sun_dxr) access|=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
        if (read) access|=D3D12_RESOURCE_STATE_COPY_SOURCE;
        transition(skin_vertices,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,access);
        const auto vertices=skin_vertices->GetGPUVirtualAddress();
        const auto sun=sun_dxr?sun_scene(scene,vertices):0;
        stage="opaque";
        list->SetPipelineState(state.Get());
        render_scene(scene,sun,vertices);
        if (read) list->CopyBufferRegion(skin_readback.Get(),0,skin_vertices.Get(),0,bytes);
        transition(skin_vertices,access,D3D12_RESOURCE_STATE_COMMON);
    }

    void unpack_skin(Frame& frame,size_t count) {
        frame.skin_positions.resize(count);
        D3D12_RANGE range{0,count*sizeof(Vertex)};
        void* p=nullptr;
        check(skin_readback->Map(0,&range,&p),"Map skin readback");
        for (size_t i=0;i<count;++i)
            std::memcpy(frame.skin_positions[i].data(),static_cast<const BYTE*>(p)+i*sizeof(Vertex),
                        sizeof(Vertex::position));
        D3D12_RANGE no_write{};
        skin_readback->Unmap(0,&no_write);
    }
};
}
#else
namespace b3d::render::dx { using SkinResources=SunResources; }
#endif
