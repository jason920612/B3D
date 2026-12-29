#pragma once
#include "src/api.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <vector>
#if defined(_WIN32) && !defined(B3D_SERVER_ONLY)
#include <d3d11.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#pragma comment(lib,"d3d11.lib")
#pragma comment(lib,"d3dcompiler.lib")
#endif

namespace b3d::animation {
#if defined(_WIN32) && !defined(B3D_SERVER_ONLY)
namespace graphics_detail {
using Microsoft::WRL::ComPtr;
using Row = std::array<float,4>;

// Packed rows use exact integer offsets below 2^24. The shader receives
// bind-space vertices, morph deltas, inverse bind rows and sampled poses.
// No CPU-transformed vertex participates in generating the shader output.
constexpr char shader[] = R"HLSL(
StructuredBuffer<float4> source : register(t0);
RWStructuredBuffer<float4> outputPoints : register(u0);
[numthreads(64,1,1)]
void main(uint3 tid : SV_DispatchThreadID) {
    uint n, stride;
    outputPoints.GetDimensions(n, stride);
    if (tid.x >= n) return;
    float3 p = source[tid.x * 2].xyz;
    uint4 span = (uint4)source[tid.x * 2 + 1];
    uint k = span.x;
    for (uint i=0; i<span.y; ++i) {
        float4 morph = source[k++];
        p += morph.xyz * morph.w;
    }
    float3 result = 0;
    for (uint j=0; j<span.z; ++j) {
        float4 rest = float4(p,1);
        float3 b = float3(dot(rest,source[k]), dot(rest,source[k+1]), dot(rest,source[k+2]));
        float4 q = source[k+3];
        float4 shift = source[k+4];
        float3 c = cross(q.xyz,b);
        result += (b + 2 * (q.w*c + cross(q.xyz,c)) + shift.xyz) * shift.w;
        k += 5;
    }
    outputPoints[tid.x] = float4(result,1);
}
)HLSL";

void checked(HRESULT hr, const char* operation) {
    if(FAILED(hr)) throw Error("CAPABILITY_UNAVAILABLE",operation,{{"hresult",static_cast<long>(hr)}});
}
Row row(const J& vector,float w) {
    return {vector.at(0).get<float>(),vector.at(1).get<float>(),vector.at(2).get<float>(),w};
}
std::vector<Row> pack(const J& skeleton,const J& pose){
    const auto& vertices=skeleton.at("vertices");
    std::vector<Row> data(2*vertices.size());
    for(size_t i=0;i<vertices.size();++i){
        const auto& v=vertices.at(i);
        const auto& joints=v.at("joints");
        auto morphs=v.value("morphs",J::object());
        if(data.size()+morphs.size()+5*joints.size()>8000000)
            throw Error("RESOURCE_EXHAUSTED","D3D11 animation input exceeds buffer budget");
        data[2*i]=row(v.at("position"),1.f);
        data[2*i+1]={float(data.size()),float(morphs.size()),float(joints.size()),0.f};
        for(const auto& [id,delta]:morphs.items())
            data.push_back(row(delta,pose.at("curves").value(id,0.f)));
        for(size_t j=0;j<joints.size();++j){
            const auto id=joints.at(j).get<std::string>();
            const auto& b=pose.at("bones").at(id);
            auto matrix=skeleton.at("inverse_binds").at(id).get<std::array<float,16>>();
            for(size_t k=0;k<12;k+=4)
                data.push_back({matrix[k],matrix[k+1],matrix[k+2],matrix[k+3]});
            data.push_back(b.at("rotation").get<Row>());
            data.push_back(row(b.at("translation"),v.at("weights").at(j).get<float>()));
        }
    }
    return data;
}
J compare(const J& skeleton,const J& pose) {
    const auto& expected=pose.at("vertices");
    if(expected.empty() || !skeleton.contains("vertices") || skeleton.at("vertices").size()!=expected.size())
        throw Error("INVALID_ARGUMENT","Graphics comparison requires skinned vertices");
    if(expected.size()>1000000)throw Error("RESOURCE_EXHAUSTED","Too many vertices to compare");
    auto data=pack(skeleton,pose);
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> context;
    constexpr D3D_FEATURE_LEVEL level=D3D_FEATURE_LEVEL_11_0;
    auto open=[&](D3D_DRIVER_TYPE type){
        return D3D11CreateDevice(nullptr,type,nullptr,0,&level,1,D3D11_SDK_VERSION,
                                device.ReleaseAndGetAddressOf(),nullptr,context.ReleaseAndGetAddressOf());
    };
    HRESULT hardware=open(D3D_DRIVER_TYPE_HARDWARE);
    if(FAILED(hardware))checked(open(D3D_DRIVER_TYPE_WARP),"D3D11 hardware and WARP unavailable");
    ComPtr<ID3DBlob> bytecode,messages;
    const auto hr=D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,"main","cs_5_0",
                             D3DCOMPILE_IEEE_STRICTNESS,0,&bytecode,&messages);
    if(FAILED(hr) && messages)
        throw Error("CAPABILITY_UNAVAILABLE","Animation compute shader compilation failed",
                    {{"diagnostic",static_cast<const char*>(messages->GetBufferPointer())}});
    checked(hr,"Compile animation compute shader");
    ComPtr<ID3D11ComputeShader> kernel;
    checked(device->CreateComputeShader(bytecode->GetBufferPointer(),bytecode->GetBufferSize(),
                                       nullptr,&kernel),"Create animation compute shader");
    D3D11_BUFFER_DESC desc{};
    desc.ByteWidth=UINT(data.size()*sizeof(Row));
    desc.StructureByteStride=sizeof(Row);
    desc.MiscFlags=D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;
    desc.BindFlags=D3D11_BIND_SHADER_RESOURCE;
    desc.Usage=D3D11_USAGE_IMMUTABLE;
    D3D11_SUBRESOURCE_DATA initial{};
    initial.pSysMem=data.data();
    ComPtr<ID3D11Buffer> input,output,staging;
    checked(device->CreateBuffer(&desc,&initial,&input),"Create animation input");
    ComPtr<ID3D11ShaderResourceView> srv;
    D3D11_SHADER_RESOURCE_VIEW_DESC readDesc{};
    readDesc.ViewDimension=D3D11_SRV_DIMENSION_BUFFER;
    readDesc.Buffer.NumElements=UINT(data.size());
    checked(device->CreateShaderResourceView(input.Get(),&readDesc,&srv),"Read animation input");
    desc.ByteWidth=UINT(expected.size()*sizeof(Row));
    desc.BindFlags=D3D11_BIND_UNORDERED_ACCESS;
    desc.Usage=D3D11_USAGE_DEFAULT;
    checked(device->CreateBuffer(&desc,nullptr,&output),"Create skinned output");
    ComPtr<ID3D11UnorderedAccessView> uav;
    D3D11_UNORDERED_ACCESS_VIEW_DESC writeDesc{};
    writeDesc.ViewDimension=D3D11_UAV_DIMENSION_BUFFER;
    writeDesc.Buffer.NumElements=UINT(expected.size());
    checked(device->CreateUnorderedAccessView(output.Get(),&writeDesc,&uav),"Bind skinned output");
    desc.Usage=D3D11_USAGE_STAGING;
    desc.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
    desc.BindFlags=desc.MiscFlags=desc.StructureByteStride=0;
    checked(device->CreateBuffer(&desc,nullptr,&staging),"Create skinned readback");
    context->CSSetShader(kernel.Get(),nullptr,0);
    context->CSSetShaderResources(0,1,srv.GetAddressOf());
    context->CSSetUnorderedAccessViews(0,1,uav.GetAddressOf(),nullptr);
    context->Dispatch(UINT((expected.size()+63)/64),1,1);
    ID3D11UnorderedAccessView* nullView=nullptr;
    context->CSSetUnorderedAccessViews(0,1,&nullView,nullptr);
    context->CopyResource(staging.Get(),output.Get());
    D3D11_MAPPED_SUBRESOURCE mapped{};
    checked(context->Map(staging.Get(),0,D3D11_MAP_READ,0,&mapped),"Read skinned vertices");
    auto points=static_cast<const Row*>(mapped.pData);
    std::vector<Row> values(points,points+expected.size());
    context->Unmap(staging.Get(),0);
    J vertices=J::array();
    double worst=0.;
    for(size_t i=0;i<values.size();++i){
        const auto& p=values[i];
        const auto ref=expected.at(i).get<std::array<double,3>>();
        const auto error=std::hypot(p[0]-ref[0],p[1]-ref[1],p[2]-ref[2]);
        if(!std::isfinite(error))throw Error("INVALID_ARGUMENT","Non-finite D3D11 vertex");
        worst=std::max(worst,error);
        vertices.push_back({p[0],p[1],p[2]});
    }
    return {{"backend",SUCCEEDED(hardware)?"d3d11_hardware":"d3d11_warp"},
            {"hardware",bool(SUCCEEDED(hardware))},{"hardware_hresult",static_cast<long>(hardware)},
            {"max_error_m",worst},{"vertices",vertices},{"vertex_count",vertices.size()}};
}
}
#endif
inline J compare_graphics(const J& compiled,const J& pose){
#if defined(_WIN32) && !defined(B3D_SERVER_ONLY)
    return graphics_detail::compare(compiled.at("skeleton"),pose);
#else
    (void)compiled; (void)pose;
    throw Error("CAPABILITY_UNAVAILABLE","D3D11 vertex comparison requires a Windows graphics build");
#endif
}
}
