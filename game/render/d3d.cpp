#include "dx_skin.hpp"
#include "capture.hpp"

namespace b3d::render::dx {
namespace {
struct Renderer final : Registration, Device, SkinResources {
    Config cfg;
    ComPtr<IDXGIFactory4> dxgi;
    ComPtr<IDXGISwapChain3> swap;
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<ID3D12Fence> fence;
    ComPtr<ID3D12QueryHeap> timestamps;
    std::unique_ptr<void,decltype(&CloseHandle)> event{nullptr,CloseHandle};
    bool pending=false;
    std::mutex record_mutex;

    Renderer(const Config& config,IDXGIFactory4* factory) : cfg(config),dxgi(factory) {}
    ~Renderer() override {
        if (pending && !lost && SUCCEEDED(device->GetDeviceRemovedReason()))
            fence->SetEventOnCompletion(serial,nullptr);
    }
    J info() const override {return data;}
    void prepare() {
        if (cfg.display_only) {
            first_plane=4;
            end_plane=5;
        }
        stage="pipeline";
        if(cfg.sun_dxr) pipeline(cfg.shader_dir,{player_sun_dxil,sizeof player_sun_dxil});
        else pipeline(cfg.shader_dir);
        rtv=heap(D3D12_DESCRIPTOR_HEAP_TYPE_RTV,5);
        dsv=heap(D3D12_DESCRIPTOR_HEAP_TYPE_DSV,1);
        srv=heap(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV,1);
        check(device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&allocator)),"CreateCommandAllocator");
        check(device->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,allocator.Get(),nullptr,IID_PPV_ARGS(&list)),"CreateCommandList");
        check(list->Close(),"Close");
        check(device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)),"CreateFence");
        event.reset(CreateEventW(nullptr,FALSE,FALSE,nullptr));
        if (!event) check(HRESULT_FROM_WIN32(GetLastError()),"CreateEvent");
        if (frequency) {
            D3D12_QUERY_HEAP_DESC q{D3D12_QUERY_HEAP_TYPE_TIMESTAMP,2};
            check(device->CreateQueryHeap(&q,IID_PPV_ARGS(&timestamps)),"CreateQueryHeap");
            buffer(times,16,true);
        }
        diagnostics();
    }
    void window(UINT w,UINT h) {
        if (!cfg.hwnd) return;
        auto hwnd=static_cast<HWND>(cfg.hwnd);
        if (swap) {
            if (w!=width || h!=height) check(swap->ResizeBuffers(2,w,h,formats[4],0),"ResizeBuffers");
            return;
        }
        DXGI_SWAP_CHAIN_DESC1 d{};
        d.Width=w;
        d.Height=h;
        d.Format=formats[4];
        d.SampleDesc.Count=1;
        d.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;
        d.BufferCount=2;
        d.SwapEffect=DXGI_SWAP_EFFECT_FLIP_DISCARD;
        ComPtr<IDXGISwapChain1> chain;
        check(dxgi->CreateSwapChainForHwnd(queue.Get(),hwnd,&d,nullptr,nullptr,&chain),"CreateSwapChainForHwnd");
        check(chain.As(&swap),"IDXGISwapChain3");
        check(dxgi->MakeWindowAssociation(hwnd,DXGI_MWA_NO_ALT_ENTER),"MakeWindowAssociation");
    }
    void wait_frame() {
        if (!pending) return;
        auto completed=fence->GetCompletedValue();
        if (completed<serial) {
            check(fence->SetEventOnCompletion(serial,event.get()),"SetEventOnCompletion");
            auto result=WaitForSingleObject(event.get(),30000);
            if (result!=WAIT_OBJECT_0)
                check(HRESULT_FROM_WIN32(result==WAIT_TIMEOUT?WAIT_TIMEOUT:GetLastError()),"WaitForSingleObject");
            completed=fence->GetCompletedValue();
        }
        if (completed==UINT64_MAX) check(DXGI_ERROR_DEVICE_REMOVED,"Fence device removed");
        if (completed<serial) check(HRESULT_FROM_WIN32(WAIT_TIMEOUT),"Fence incomplete");
        pending=false;
    }
    Frame draw(const Scene& scene,UINT w,UINT h,bool read) override {
        std::lock_guard lock(record_mutex);
        auto start=Clock::now();
        Frame frame;
        auto& m=frame.metrics;
        if (!w || !h || w>16384 || h>16384) throw Error("INVALID_ARGUMENT","D3D12 dimensions out of range");
#if defined(B3D_RENDER) && defined(B3D_HAS_ANIMATION)
        const bool skin=!scene.skin_rows.empty();
#endif
        stage="upload";
        wait_frame();
        diagnostics();
#if defined(B3D_RENDER) && defined(B3D_HAS_ANIMATION)
        if (skin) prepare_skin(scene,read);
#endif
        window(w,h);
        resize(w,h,read);
        check(allocator->Reset(),"Allocator reset");
        check(list->Reset(allocator.Get(),state.Get()),"List reset");
        if (timestamps) list->EndQuery(timestamps.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0);
        assets(scene);
#if defined(B3D_RENDER) && defined(B3D_HAS_ANIMATION)
        if (skin) draw_skin(scene,read,cfg.sun_dxr);
        else
#endif
        {
            auto sun=cfg.sun_dxr?sun_scene(scene):0;
            stage="opaque";
            render_scene(scene,sun);
        }
        if (read) copy_planes();
        Resource back;
        if (swap) {
            stage="display";
            check(swap->GetBuffer(swap->GetCurrentBackBufferIndex(),IID_PPV_ARGS(&back)),"GetBuffer");
            transition(back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_COPY_DEST);
            transition(targets[4],D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_COPY_SOURCE);
            list->CopyResource(back.Get(),targets[4].Get());
            transition(targets[4],D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_RENDER_TARGET);
            transition(back,D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATE_PRESENT);
        }
        if (timestamps) {
            list->EndQuery(timestamps.Get(),D3D12_QUERY_TYPE_TIMESTAMP,1);
            list->ResolveQueryData(timestamps.Get(),D3D12_QUERY_TYPE_TIMESTAMP,0,2,times.Get(),0);
        }
        check(list->Close(),"Close command list");
        diagnostics();
        stage="submit";
        inject_device_loss(stage);
        ID3D12CommandList* work[]={list.Get()};
        queue->ExecuteCommandLists(1,work);
        auto submitted=Clock::now();
        // Present 也會在此佇列使用 back buffer。縮放或關閉前的 fence
        // 必須排在 Present 後面，才可讓 DXGI 安全釋放舊影像。
        HRESULT present_result=swap?swap->Present(cfg.vsync?1:0,0):S_FALSE;
        auto returned=Clock::now();
        check(queue->Signal(fence.Get(),++serial),"Signal");
        pending=true;
        double present_ms=0;
        bool presented=false;
        if (swap) {
            stage="present";
            present_ms=std::chrono::duration<double,std::milli>(returned-submitted).count();
            check(present_result,"Present");
            presented=present_result==S_OK;
            if (presented) m["present_return_ns"]=std::chrono::duration_cast<std::chrono::nanoseconds>(returned.time_since_epoch()).count();
        }
        stage="wait";
        wait_frame();
        diagnostics();
        inject_device_loss(stage);
        asset=scene.asset_digest;
        if (staging && asset.empty()) dynamic_rgba=scene.rgba;
        UINT64 bytes=allocated(bool(swap))+sun_bytes;
        UINT64 read_bytes=read?UINT64(w)*h*(cfg.display_only?4:24):0;
        staging.Reset();
#if defined(B3D_RENDER) && defined(B3D_HAS_ANIMATION)
        bytes+=size(skin_source)+size(skin_vertices)+size(skin_readback);
        if (skin) {
            m["skin_vertices"]=scene.vertices.size();
            if (read) {
                stage="skin_readback";
                unpack_skin(frame,scene.vertices.size());
                read_bytes+=scene.vertices.size()*sizeof(Vertex);
            }
        }
#endif
        if (read) {
            stage="readback";
            unpack(frame);
            diagnostics();
            inject_device_loss(stage);
        }
        m["readback_ms"]=read?elapsed(submitted):0;
        m["readback_bytes"]=read_bytes;
        m["texture_uploads"]=texture_uploads;
        m["gpu_ms"]=nullptr;
        if (timestamps) {
            void* ptr=nullptr;
            check(times->Map(0,nullptr,&ptr),"Read timestamps");
            UINT64 samples[2];
            std::memcpy(samples,ptr,sizeof samples);
            D3D12_RANGE noWrite{};
            times->Unmap(0,&noWrite);
            if (samples[1]>=samples[0]) m["gpu_ms"]=double(samples[1]-samples[0])*1000.0/double(frequency);
        }
        diagnostics();
        m["submission"]=serial;
        m["cpu_ms"]=std::chrono::duration<double,std::milli>(submitted-start).count();
        m["presented"]=presented;
        m["present_wait_ms"]=present_ms;
        m["vsync"]=cfg.vsync;
        m["present_mode"]=swap?(cfg.vsync?"FIFO":"IMMEDIATE"):"offscreen";
        m["allocated_bytes"]=bytes;
        m["validation_errors"]=messages?J(0):J(nullptr);
        return frame;
    }
};
}
}
namespace b3d::render {
J probe_d3d12() {
    std::lock_guard lock(dx::init_mutex);
    auto f=dx::factory();
    J result=J::array();
    for (UINT i=0;;++i) {
        dx::ComPtr<IDXGIAdapter1> adapter;
        HRESULT hr=f->EnumAdapters1(i,&adapter);
        if (hr==DXGI_ERROR_NOT_FOUND) break;
        if (FAILED(hr)) throw Error("CAPABILITY_UNAVAILABLE","EnumAdapters1",{{"hresult",dx::hexhr(hr)}});
        DXGI_ADAPTER_DESC1 desc{};
        if (FAILED(adapter->GetDesc1(&desc))) continue;
        auto data=dx::identify(adapter.Get(),desc);
        try {
            dx::Context c;
            c.initialize(adapter.Get(),data,{});
            data=c.data;
        } catch (const Error& e) {
            data["reason"]=e.what();
            data["details"]=e.details;
        }
        result.push_back(std::move(data));
    }
    return result;
}

GPU make_d3d12(const Config& cfg) {
    std::lock_guard lock(dx::init_mutex);
    dx::ensure_debug(cfg.debug);
    auto f=dx::factory();
    J failures=J::array();
    for (UINT i=0;;++i) {
        dx::ComPtr<IDXGIAdapter1> adapter;
        HRESULT hr=f->EnumAdapters1(i,&adapter);
        if (hr==DXGI_ERROR_NOT_FOUND) break;
        if (FAILED(hr)) throw Error("CAPABILITY_UNAVAILABLE","EnumAdapters1",{{"hresult",dx::hexhr(hr)}});
        DXGI_ADAPTER_DESC1 desc{};
        if (FAILED(adapter->GetDesc1(&desc))) continue;
        auto data=dx::identify(adapter.Get(),desc);
        if (!cfg.adapter_id.empty() && cfg.adapter_id!=dx::adapter_id(desc)) continue;
        auto r=std::make_unique<dx::Renderer>(cfg,f.Get());
        try {
            r->initialize(adapter.Get(),data,cfg);
            if(cfg.sun_dxr) r->require_sun();
        }
        catch (const Error& e) {
            if (e.code!="CAPABILITY_UNAVAILABLE" || !cfg.adapter_id.empty()) throw;
            failures.push_back({{"adapter_id",data["adapter_id"]},{"reason",e.what()},{"details",e.details}});
            continue;
        }
        r->prepare();
        r->registered=true;
        ++dx::live_devices;
        return r;
    }
    throw Error("CAPABILITY_UNAVAILABLE","No qualifying D3D12 adapter",{{"excluded",failures}});
}
}

