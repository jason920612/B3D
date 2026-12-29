#pragma once
#include "dx_device.hpp"

namespace b3d::render::dx {
struct Pipeline : Context {
    ComPtr<ID3D12RootSignature> root;
    ComPtr<ID3D12PipelineState> state;
    void pipeline(const Path& dir,D3D12_SHADER_BYTECODE sun_shader={}) {
        D3D12_DESCRIPTOR_RANGE srv{D3D12_DESCRIPTOR_RANGE_TYPE_SRV,1,0,0,0};
        D3D12_ROOT_PARAMETER parameters[3]{};
        parameters[0].ParameterType=D3D12_ROOT_PARAMETER_TYPE_CBV;
        parameters[1].ParameterType=D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
        parameters[1].DescriptorTable={1,&srv};
        parameters[1].ShaderVisibility=D3D12_SHADER_VISIBILITY_PIXEL;
        parameters[2].ParameterType=D3D12_ROOT_PARAMETER_TYPE_SRV;
        parameters[2].Descriptor={1,0};
        parameters[2].ShaderVisibility=D3D12_SHADER_VISIBILITY_PIXEL;
        D3D12_STATIC_SAMPLER_DESC sampler{};
        sampler.Filter=D3D12_FILTER_MIN_MAG_LINEAR_MIP_POINT;
        sampler.AddressU=sampler.AddressV=sampler.AddressW=D3D12_TEXTURE_ADDRESS_MODE_WRAP;
        sampler.MaxAnisotropy=1;
        sampler.ComparisonFunc=D3D12_COMPARISON_FUNC_ALWAYS;
        sampler.ShaderVisibility=D3D12_SHADER_VISIBILITY_PIXEL;
        D3D12_ROOT_SIGNATURE_DESC desc{sun_shader.BytecodeLength?3u:2u,parameters,1,&sampler,D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT};
        ComPtr<ID3DBlob> binary;
        check(D3D12SerializeRootSignature(&desc,D3D_ROOT_SIGNATURE_VERSION_1,&binary,nullptr),"SerializeRootSignature");
        check(device->CreateRootSignature(0,binary->GetBufferPointer(),binary->GetBufferSize(),IID_PPV_ARGS(&root)),"CreateRootSignature");

        static_assert(sizeof(Vertex)==32 && sizeof(Instance)==160 && sizeof(Constants)==224);
        constexpr auto row=[](const char* name,UINT n,UINT offset,DXGI_FORMAT format=DXGI_FORMAT_R32G32B32A32_FLOAT) {
            return D3D12_INPUT_ELEMENT_DESC{name,n,format,1,offset,D3D12_INPUT_CLASSIFICATION_PER_INSTANCE_DATA,1};
        };
        const D3D12_INPUT_ELEMENT_DESC elements[]={
            {"POSITION",0,DXGI_FORMAT_R32G32B32_FLOAT,0,0},
            {"NORMAL",0,DXGI_FORMAT_R32G32B32_FLOAT,0,12},
            {"TEXCOORD",0,DXGI_FORMAT_R32G32_FLOAT,0,24},
            row("MODEL",0,0),row("MODEL",1,16),row("MODEL",2,32),row("MODEL",3,48),
            row("INORMAL",0,64),row("INORMAL",1,80),row("INORMAL",2,96),
            row("COLOR",0,128),row("ID",0,144,DXGI_FORMAT_R32_UINT),row("LAYER",0,148,DXGI_FORMAT_R32_UINT)
        };
        auto vs=read_file(dir/"vs.dxil"), ps=read_file(dir/"ps.dxil");
        D3D12_GRAPHICS_PIPELINE_STATE_DESC p{};
        p.pRootSignature=root.Get();
        p.VS={vs.data(),vs.size()};
        p.PS={ps.data(),ps.size()};
        if(sun_shader.BytecodeLength) p.PS=sun_shader;
        p.InputLayout={elements,UINT(std::size(elements))};
        p.PrimitiveTopologyType=D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
        p.RasterizerState.FillMode=D3D12_FILL_MODE_SOLID;
        p.RasterizerState.CullMode=D3D12_CULL_MODE_BACK;
        p.RasterizerState.FrontCounterClockwise=TRUE;
        p.RasterizerState.DepthClipEnable=TRUE;
        p.DepthStencilState.DepthEnable=TRUE;
        p.DepthStencilState.DepthWriteMask=D3D12_DEPTH_WRITE_MASK_ALL;
        p.DepthStencilState.DepthFunc=D3D12_COMPARISON_FUNC_GREATER_EQUAL;
        p.DSVFormat=formats[5];
        p.SampleMask=UINT_MAX;
        p.SampleDesc.Count=1;
        p.NumRenderTargets=5;
        std::copy_n(formats,5,p.RTVFormats);
        for (auto& r:p.BlendState.RenderTarget) {
            r.SrcBlend=r.SrcBlendAlpha=D3D12_BLEND_ONE;
            r.DestBlend=r.DestBlendAlpha=D3D12_BLEND_ZERO;
            r.BlendOp=r.BlendOpAlpha=D3D12_BLEND_OP_ADD;
            r.LogicOp=D3D12_LOGIC_OP_NOOP;
            r.RenderTargetWriteMask=D3D12_COLOR_WRITE_ENABLE_ALL;
        }
        check(device->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&state)),"CreateGraphicsPipelineState");
    }
};
}
