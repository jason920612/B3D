// Offline M12 route test. Rasterize the pages the native stream actually committed.
#include "world/stream.hpp"
#include "world/generate.hpp"
#include <windows.h>
#include <psapi.h>
#include <d3d12.h>
#include <d3dcompiler.h>
#include <dxgi1_4.h>
#include <wrl/client.h>
#include <array>
#include <chrono>
#include <cmath>
#include <cstring>
#include <fstream>
#include <iostream>
#include <set>
#include <thread>
#include <vector>

using namespace b3d;
using Microsoft::WRL::ComPtr;
namespace {
using U=std::uint64_t;
using Clock=std::chrono::steady_clock;
using Resource=ComPtr<ID3D12Resource>;
using Vec=std::array<float,3>;
constexpr UINT W=1920,H=1080,pitch=W*4,slots=128,capacity=8192;
constexpr U ram_limit=4ull<<30,vram_limit=3ull<<30;
U ns(Clock::time_point start) {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now()-start).count();
}
void demand(bool ok,const std::string& message) {
    if(!ok) throw std::runtime_error(message);
}
void hr(HRESULT result) {demand(SUCCEEDED(result),"D3D12 HRESULT "+std::to_string(result));}
struct Vertex { Vec point,color; };
constexpr UINT slot_bytes=capacity*sizeof(Vertex);
struct Slot {UINT index,vertices;};

// Tessellate native terrain, then use the same bounds and facade as the stored entities.
std::vector<Vertex> geometry(const J& page) {
    std::vector<Vertex> mesh;
    mesh.reserve(capacity);
    auto quad=[&](Vec a,Vec b,Vec c,Vec d,Vec tint) {
        for(Vec v:{a,b,c,a,c,d}) mesh.push_back({v,tint});
    };
    auto vertex=[&](int x,int y) {
        return Vec{float(x),float(y),float(world::terrain_height(page,x,y))};
    };
    for(int y=0;y<256;y+=16) for(int x=0;x<256;x+=16) {
        auto a=vertex(x,y),b=vertex(x+16,y),c=vertex(x+16,y+16),d=vertex(x,y+16);
        float h=(a[2]+b[2]+c[2]+d[2])*.25f;
        Vec tint=h< -1 ? Vec{.05f,.33f+h*.02f,.5f+h*.02f} :
            h<0 ? Vec{.78f,.70f,.48f} : Vec{.23f,.44f+h*.014f,.21f};
        quad(a,b,c,d,tint);
    }
    for(const auto& e:page.at("entities")) {
        auto p=e.at("local").get<Vec>(),r=e.at("half_extent").get<Vec>();
        auto kind=e.at("kind").get<std::string>();
        Vec tint=kind=="tree" ? Vec{.08f,.27f,.11f} :
                 kind=="road" ? Vec{.24f,.25f,.29f} :
                 kind=="lighthouse" ? Vec{.99f,.93f,.84f} :
                 e.value("facade","")=="blue" ? Vec{.13f,.29f,.8f} : Vec{.83f,.40f,.22f};
        Vec corners[8];
        for(int i=0;i<8;++i) for(int j=0;j<3;++j)
            corners[i][j]=p[j]+((i&(1<<j))?r[j]:-r[j]);
        constexpr int faces[][4]={{4,5,7,6},{0,1,5,4},{1,3,7,5},{3,2,6,7},{2,0,4,6},{0,1,3,2}};
        for(auto& f:faces) {
            auto color=tint;
            if(f[0]!=4) for(auto& v:color) v*=.72f;
            quad(corners[f[0]],corners[f[1]],corners[f[2]],corners[f[3]],color);
        }
    }
    demand(mesh.size()<=capacity,"per-cell vertex capacity exceeded");
    return mesh;
}
const char shader[]=R"(
cbuffer Camera:register(b0){ float2 cellDelta; float localX; float heading; };
struct Out {float4 p:SV_POSITION; float3 c:COLOR;};
Out vs(float3 pos:POSITION,float3 color:COLOR) {
    float2 q=pos.xy+cellDelta-float2(localX,32);
    // Separate orthographic cameras. The second looks slightly along the coast.
    float2 projected=float2(q.x-heading*q.y,q.y+heading*q.x);
    Out o;
    o.p=float4(projected.x/180,(projected.y*.8+pos.z*.6)/101.25,
               .5+(projected.y*.6-pos.z*.8)/2400,1);
    o.c=color;
    return o;
}
float4 ps(Out i):SV_TARGET{return float4(i.c,1);}
)";
ComPtr<ID3DBlob> compile(const char* entry,const char* target) {
    ComPtr<ID3DBlob> code,diagnostics;
    auto status=D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,entry,target,0,0,&code,&diagnostics);
    if(FAILED(status)&&diagnostics) std::cerr<<static_cast<char*>(diagnostics->GetBufferPointer());
    hr(status);
    return code;
}

struct Views {
    ComPtr<IDXGIAdapter3> adapter;
    ComPtr<ID3D12Device> device;
    ComPtr<ID3D12CommandQueue> queue;
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<ID3D12GraphicsCommandList> list;
    ComPtr<ID3D12Fence> fence;
    ComPtr<ID3D12RootSignature> signature;
    ComPtr<ID3D12PipelineState> pso;
    ComPtr<ID3D12DescriptorHeap> colors,depths;
    Resource gpu,upload,depth;
    Resource color[2],readback[2];
    UINT stride=0;
    U vram=0,staging=0;
    std::map<std::string,Slot> cells;
    std::string name;
    D3D12_CPU_DESCRIPTOR_HANDLE rtv(UINT eye) const {
        auto handle=colors->GetCPUDescriptorHandleForHeapStart();
        handle.ptr+=SIZE_T(eye)*stride;
        return handle;
    }
    Resource make(D3D12_RESOURCE_DESC desc,D3D12_HEAP_TYPE type,D3D12_RESOURCE_STATES state) {
        auto bytes=device->GetResourceAllocationInfo(0,1,&desc).SizeInBytes;
        auto& total=type==D3D12_HEAP_TYPE_DEFAULT?vram:staging;
        demand(bytes<=vram_limit-total,"GPU allocation exceeds streaming budget");
        D3D12_HEAP_PROPERTIES heap{};
        heap.Type=type;
        heap.CreationNodeMask=heap.VisibleNodeMask=1;
        Resource r;
        hr(device->CreateCommittedResource(&heap,D3D12_HEAP_FLAG_NONE,&desc,state,nullptr,IID_PPV_ARGS(&r)));
        total+=bytes;
        return r;
    }
    Views() {
        ComPtr<IDXGIFactory4> factory;
        hr(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
        for(UINT i=0;!device;++i) {
            ComPtr<IDXGIAdapter1> cand;
            hr(factory->EnumAdapters1(i,&cand));
            DXGI_ADAPTER_DESC1 d{};
            hr(cand->GetDesc1(&d));
            if((d.Flags&DXGI_ADAPTER_FLAG_SOFTWARE)!=0) continue;
            if(FAILED(D3D12CreateDevice(cand.Get(),D3D_FEATURE_LEVEL_11_0,IID_PPV_ARGS(&device)))) continue;
            hr(cand.As(&adapter));
            char text[1024]{};
            demand(WideCharToMultiByte(CP_UTF8,0,d.Description,-1,text,sizeof(text),nullptr,nullptr)>0,"adapter name");
            name=text;
        }
        D3D12_COMMAND_QUEUE_DESC q{};
        hr(device->CreateCommandQueue(&q,IID_PPV_ARGS(&queue)));
        hr(device->CreateCommandAllocator(q.Type,IID_PPV_ARGS(&allocator)));
        hr(device->CreateCommandList(0,q.Type,allocator.Get(),nullptr,IID_PPV_ARGS(&list)));
        hr(list->Close());
        hr(device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)));
        D3D12_DESCRIPTOR_HEAP_DESC hd{};
        hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_RTV; hd.NumDescriptors=2;
        hr(device->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&colors)));
        stride=device->GetDescriptorHandleIncrementSize(hd.Type);
        hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_DSV; hd.NumDescriptors=1;
        hr(device->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&depths)));

        D3D12_RESOURCE_DESC r{};
        r.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER; r.Width=slots*slot_bytes; r.Height=1;
        r.DepthOrArraySize=r.MipLevels=1; r.SampleDesc.Count=1; r.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        gpu=make(r,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_VERTEX_AND_CONSTANT_BUFFER);
        upload=make(r,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        r.Width=H*pitch;
        for(auto& rb:readback) rb=make(r,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        r.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D; r.Width=W; r.Height=H;
        r.Layout=D3D12_TEXTURE_LAYOUT_UNKNOWN; r.Format=DXGI_FORMAT_R8G8B8A8_UNORM;
        r.Flags=D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET;
        for(UINT i=0;i<2;++i) {
            color[i]=make(r,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COPY_SOURCE);
            device->CreateRenderTargetView(color[i].Get(),nullptr,rtv(i));
        }
        r.Format=DXGI_FORMAT_D32_FLOAT; r.Flags=D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL;
        depth=make(r,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_DEPTH_WRITE);
        device->CreateDepthStencilView(depth.Get(),nullptr,depths->GetCPUDescriptorHandleForHeapStart());
        pipeline();
    }
    void pipeline() {
        D3D12_ROOT_PARAMETER param{};
        param.ParameterType=D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
        param.Constants={0,0,4};
        param.ShaderVisibility=D3D12_SHADER_VISIBILITY_VERTEX;
        D3D12_ROOT_SIGNATURE_DESC desc{};
        desc.NumParameters=1; desc.pParameters=&param;
        desc.Flags=D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT;
        ComPtr<ID3DBlob> serialized;
        hr(D3D12SerializeRootSignature(&desc,D3D_ROOT_SIGNATURE_VERSION_1,&serialized,nullptr));
        hr(device->CreateRootSignature(0,serialized->GetBufferPointer(),serialized->GetBufferSize(),IID_PPV_ARGS(&signature)));
        auto vs=compile("vs","vs_5_0"),ps=compile("ps","ps_5_0");
        D3D12_INPUT_ELEMENT_DESC attributes[]{
            {"POSITION",0,DXGI_FORMAT_R32G32B32_FLOAT,0,0,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0},
            {"COLOR",0,DXGI_FORMAT_R32G32B32_FLOAT,0,12,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0}};
        D3D12_GRAPHICS_PIPELINE_STATE_DESC p{};
        p.pRootSignature=signature.Get();
        p.VS={vs->GetBufferPointer(),vs->GetBufferSize()}; p.PS={ps->GetBufferPointer(),ps->GetBufferSize()};
        p.InputLayout={attributes,2}; p.PrimitiveTopologyType=D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
        p.SampleMask=UINT_MAX; p.SampleDesc.Count=1;
        p.RasterizerState.FillMode=D3D12_FILL_MODE_SOLID;
        p.RasterizerState.CullMode=D3D12_CULL_MODE_NONE;
        p.RasterizerState.DepthClipEnable=TRUE;
        p.DepthStencilState.DepthEnable=TRUE;
        p.DepthStencilState.DepthWriteMask=D3D12_DEPTH_WRITE_MASK_ALL;
        p.DepthStencilState.DepthFunc=D3D12_COMPARISON_FUNC_LESS_EQUAL;
        p.BlendState.RenderTarget[0].RenderTargetWriteMask=D3D12_COLOR_WRITE_ENABLE_ALL;
        p.NumRenderTargets=1; p.RTVFormats[0]=DXGI_FORMAT_R8G8B8A8_UNORM;
        p.DSVFormat=DXGI_FORMAT_D32_FLOAT;
        hr(device->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&pso)));
    }
    void barrier(Resource& r,D3D12_RESOURCE_STATES from,D3D12_RESOURCE_STATES to) {
        D3D12_RESOURCE_BARRIER b{};
        b.Transition={r.Get(),D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,from,to};
        list->ResourceBarrier(1,&b);
    }
    U reset_ns=0,upload_bytes=0,fence_ns=0,building_ns=0;
    void commit(const world::StreamPages& pages) {
        auto reset_begin=Clock::now();
        hr(allocator->Reset()); hr(list->Reset(allocator.Get(),pso.Get()));
        reset_ns=ns(reset_begin); upload_bytes=0; building_ns=0;
        std::erase_if(cells,[&](auto& pair){return !pages.contains(pair.first);});
        if(cells.size()==pages.size()) return;
        demand(pages.size()<=slots,"required vertex pages exceed fixed arena");
        std::array<bool,slots> busy{};
        for(auto& [_,s]:cells) busy.at(s.index)=true;
        barrier(gpu,D3D12_RESOURCE_STATE_VERTEX_AND_CONSTANT_BUFFER,D3D12_RESOURCE_STATE_COPY_DEST);
        D3D12_RANGE empty{0,0};
        void* ptr=nullptr;
        hr(upload->Map(0,&empty,&ptr));
        UINT next=0;
        for(auto& [id,page]:pages) if(!cells.contains(id)) {
            while(busy.at(next)) ++next;
            auto gen=Clock::now();
            auto mesh=geometry(*page);
            building_ns+=ns(gen);
            auto offset=next*slot_bytes,bytes=UINT(mesh.size()*sizeof(Vertex));
            upload_bytes+=bytes;
            std::memcpy(static_cast<char*>(ptr)+offset,mesh.data(),bytes);
            list->CopyBufferRegion(gpu.Get(),offset,upload.Get(),offset,bytes);
            cells.emplace(id,Slot{next++,UINT(mesh.size())});
        }
        upload->Unmap(0,nullptr);
        barrier(gpu,D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATE_VERTEX_AND_CONSTANT_BUFFER);
    }
    UINT draw(UINT eye,int origin,float local_x) {
        auto& target=color[eye];
        barrier(target,D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_RENDER_TARGET);
        auto out=rtv(eye),z=depths->GetCPUDescriptorHandleForHeapStart();
        list->OMSetRenderTargets(1,&out,FALSE,&z);
        constexpr float clear[4]{0,0,0,1};
        list->ClearRenderTargetView(out,clear,0,nullptr);
        list->ClearDepthStencilView(z,D3D12_CLEAR_FLAG_DEPTH,1,0,0,nullptr);
        UINT vertices=0;
        for(int dx=-2;dx<=2;++dx) for(int y=-2;y<=2;++y) {
            auto s=cells.at(std::to_string(origin+dx)+","+std::to_string(y));
            auto start=s.index*capacity;
            const float camera[]={float(dx*256),float(y*256),local_x,eye?.20f:0.f};
            list->SetGraphicsRoot32BitConstants(0,4,camera,0);
            list->DrawInstanced(s.vertices,1,start,0);
            vertices+=s.vertices;
        }
        barrier(target,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_COPY_SOURCE);
        D3D12_TEXTURE_COPY_LOCATION src{},dst{};
        src.pResource=target.Get();
        src.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
        dst.pResource=readback[eye].Get();
        dst.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
        dst.PlacedFootprint.Footprint={DXGI_FORMAT_R8G8B8A8_UNORM,W,H,1,pitch};
        list->CopyTextureRegion(&dst,0,0,0,&src,nullptr);
        return vertices;
    }
    J render(U frame,const J& sources) {
        D3D12_VIEWPORT viewport{0,0,float(W),float(H),0,1};
        D3D12_RECT scissor{0,0,LONG(W),LONG(H)};
        list->RSSetViewports(1,&viewport); list->RSSetScissorRects(1,&scissor);
        list->SetGraphicsRootSignature(signature.Get());
        D3D12_VERTEX_BUFFER_VIEW view{gpu->GetGPUVirtualAddress(),slots*slot_bytes,sizeof(Vertex)};
        list->IASetVertexBuffers(0,1,&view);
        list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        J images=J::array();
        for(UINT i=0;i<2;++i) {
            auto& position=sources.at("view"+std::to_string(i)).at("position");
            int origin=std::stoi(position.at("cell").at(0).get<std::string>());
            float local=position.at("local").at(0).get<float>();
            UINT count=draw(i,origin,local);
            images.push_back({{"x",origin*256.+local},{"origin",origin},{"vertices",count}});
        }
        hr(list->Close());
        ID3D12CommandList* commands[]={list.Get()};
        queue->ExecuteCommandLists(1,commands);
        hr(queue->Signal(fence.Get(),frame));
        // No slot reuse until the copies for both camera outputs have retired.
        auto wait=Clock::now();
        hr(fence->SetEventOnCompletion(frame,nullptr));
        fence_ns=ns(wait);
        hr(device->GetDeviceRemovedReason());
        return images;
    }
    void inspect(J& images,U frame,const Path& folder,bool save) {
        for(UINT i=0;i<2;++i) {
            void* mapped=nullptr;
            hr(readback[i]->Map(0,nullptr,&mapped));
            auto* data=static_cast<const char*>(mapped);
            std::string rgb;
            rgb.reserve(W*H*3/16);
            UINT covered=0;
            for(UINT y=0;y<H;y+=4) for(UINT x=0;x<W;x+=4) {
                auto v=data+y*pitch+x*4;
                rgb.append(v,3);
                covered+=(v[0]|v[1]|v[2])!=0;
            }
            images[i]["hash"]=sha256(rgb);
            images[i]["covered"]=covered;
            if(save) {
                std::ofstream ppm(folder/("view-"+std::to_string(i)+"-"+std::to_string(frame)+".ppm"),std::ios::binary);
                ppm.exceptions(std::ios::failbit|std::ios::badbit);
                ppm<<"P6\n"<<W<<" "<<H<<"\n255\n";
                std::array<char,W*3> row{};
                for(UINT y=0;y<H;++y) {
                    for(UINT x=0;x<W;++x) std::memcpy(row.data()+x*3,data+y*pitch+x*4,3);
                    ppm.write(row.data(),row.size());
                }
                ppm.close();
            }
            D3D12_RANGE empty{0,0};
            readback[i]->Unmap(0,&empty);
        }
    }
};

int run(const Path& root,const std::string& id,const Path& out,UINT frames) {
    demand(frames>=2&&frames<=9000,"frames must be 2..9000");
    demand(std::filesystem::create_directory(out),"choose a new output folder");
    const UINT warm=frames==9000?1800:0;
    J sources=J::array();
    for(int i=0;i<2;++i) sources.push_back({
        {"source_id","view"+std::to_string(i)},{"position",{-2200+150*i,32,2}},
        {"velocity_mps",{30,0,0}},{"radius",2},{"prefetch",4}});
    J request={{"targets",{id}},{"parameters",{{"tick",1},{"sources",sources},
        {"route",{{"frames",frames}}},{"budget",{{"ram_bytes",ram_limit},{"vram_bytes",vram_limit}}}}}};
    auto cold=Clock::now();
    Views views;
    std::ofstream trace(out/"frames.jsonl",std::ios::binary);
    trace.exceptions(std::ios::badbit|std::ios::failbit);
    auto start=Clock::now(),phase=start;
    auto result=world::observed_route(root,request,[&](const J& response,const world::StreamPages& pages){
        U frame=response.at("requested_tick").get<U>();
        if(!response.at("committed").get<bool>()){
            trace<<response.dump()<<'\n';
            throw std::runtime_error("streaming blocked");
        }
        ULONG64 a=0,b=0;
        demand(QueryThreadCycleTime(GetCurrentThread(),&a)!=FALSE,"cycle counter");
        auto publication=Clock::now();
        views.commit(pages);
        auto extra=ns(publication);
        demand(QueryThreadCycleTime(GetCurrentThread(),&b)!=FALSE,"cycle counter");
        auto graphics=Clock::now();
        auto images=views.render(frame,response.at("sources"));
        auto render=ns(graphics);
        auto inspect=Clock::now();
        views.inspect(images,frame,out,frame==1||frame==warm+1||frame==frames);
        auto capture_ns=ns(inspect);
        DXGI_QUERY_VIDEO_MEMORY_INFO usage{};
        hr(views.adapter->QueryVideoMemoryInfo(0,DXGI_MEMORY_SEGMENT_GROUP_LOCAL,&usage));
        PROCESS_MEMORY_COUNTERS_EX mem{};
        demand(GetProcessMemoryInfo(GetCurrentProcess(),reinterpret_cast<PROCESS_MEMORY_COUNTERS*>(&mem),
                                    sizeof(mem))!=FALSE,"process counters");
        J vertices=J::object();
        for(auto& [key,s]:views.cells) vertices[key]=s.vertices;
        J row={{"frame",frame},{"views",images},{"render_ns",render},
            {"commit_ns",U(response.at("commit_ms").get<double>()*1e6)+extra},
            {"step_ns",U(response.at("step_ms").get<double>()*1e6)+extra},
            {"cell_vertices",vertices},{"ram_private",mem.PrivateUsage},{"ram_peak",mem.PeakPagefileUsage},
            {"ram_staging",views.staging},{"vram_resident",views.vram},{"vram_usage",usage.CurrentUsage}};
        row["profile"]=response.at("profile");
        row["profile"].update({{"prepare_ns",extra},{"prepare_cycles",b-a},{"reset_ns",views.reset_ns},
            {"build_vertices_ns",views.building_ns},{"upload_bytes",views.upload_bytes},
            {"fence_ns",views.fence_ns},{"inspect_ns",capture_ns}});
        for(auto field:{"tick","required","required_reads","reads","unloaded","active","missing","fallback_lod"})
            row[field]=response.at(field);
        auto due=phase+std::chrono::nanoseconds((frame-(frame>warm?warm:0))*1'000'000'000ull/60);
        std::this_thread::sleep_until(due);
        auto end=Clock::now();
        if(frame==warm) phase=end;
        row["elapsed_ns"]=std::chrono::duration_cast<std::chrono::nanoseconds>(end-start).count();
        if(frame==1) row["cold_ns"]=ns(cold);
        trace<<row.dump()<<'\n';
        if(frame%60==0) trace.flush();
    });
    trace.close();
    request["parameters"]={{"tick",frames+1},{"budget",{{"ram_bytes",1}}}};
    auto deficit=world::stream(root,request);
    demand(!deficit.at("committed").get<bool>()&&deficit.at("tick")==frames,"partial budget commit");
    J summary={{"revision",result.at("revision")},{"adapter",views.name},{"seed",42},
        {"pid",GetCurrentProcessId()},{"timing","paced_60hz"},{"warmup",warm},{"frames",frames},
        {"ram_budget",ram_limit},{"vram_budget",vram_limit},{"deficit",deficit},
        {"log_id",result.at("log_id")},{"backend","d3d12"},{"resolution",{W,H}}};
    atomic_write(out/"result.json",summary.dump());
    std::cout<<J{{"frames",frames},{"outcome","complete"},{"adapter",views.name}}.dump()<<'\n';
    return 0;
}
}
int main(int argc,char** argv) {
    try {
        if(argc==2&&std::string(argv[1])=="--capabilities") {
            std::cout<<R"({"operation":"M12-A05","backend":"d3d12","views":2,"offscreen":true,"width":1920,"height":1080,"max_ticks":9000})"<<'\n';
            return 0;
        }
        demand(argc==5,"usage: b3d-stream-views ROOT NEW_INSTANCE NEW_OUTPUT FRAMES");
        return run(argv[1],argv[2],argv[3],UINT(std::stoul(argv[4])));
    } catch(const std::exception& e) {
        std::cerr<<e.what()<<'\n';return 1;
    }
}
