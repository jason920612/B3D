#pragma once
#include "dx_pipeline.hpp"

namespace b3d::render::dx {
struct Resources : Pipeline {
    ComPtr<ID3D12GraphicsCommandList> list;
    ComPtr<ID3D12DescriptorHeap> rtv,dsv,srv;
    Resource targets[6],pixels,texture,staging,verts,indices,instances,constants,times;
    D3D12_PLACED_SUBRESOURCE_FOOTPRINT layouts[5]{};
    UINT first_plane=0,end_plane=4;
    UINT width{},height{};
    std::string asset;
    std::vector<uint8_t> dynamic_rgba;
    UINT texture_uploads=0;
    ComPtr<ID3D12DescriptorHeap> heap(D3D12_DESCRIPTOR_HEAP_TYPE type,UINT count) {
        D3D12_DESCRIPTOR_HEAP_DESC desc{type,count};
        if (type==D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV) desc.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;
        ComPtr<ID3D12DescriptorHeap> h;
        check(device->CreateDescriptorHeap(&desc,IID_PPV_ARGS(&h)),"CreateDescriptorHeap");
        return h;
    }
    UINT64 size(const Resource& res) {
        if (!res) return 0;
        auto d=res->GetDesc();
        return device->GetResourceAllocationInfo(0,1,&d).SizeInBytes;
    }
    UINT64 allocated(bool window) {
        UINT64 total=size(pixels)+size(texture)+size(staging)+size(verts)+size(indices)+size(instances)+size(constants)+size(times);
        for (auto& t: targets) total+=size(t);
        if (window) total+=2*size(targets[4]);
        return total;
    }
    void create(Resource& resource,const D3D12_RESOURCE_DESC& desc,D3D12_HEAP_TYPE type,
                D3D12_RESOURCE_STATES initial,const D3D12_CLEAR_VALUE* clear=nullptr) {
        D3D12_HEAP_PROPERTIES properties{type};
        resource.Reset();
        auto hr=device->CreateCommittedResource(&properties,D3D12_HEAP_FLAG_NONE,&desc,initial,clear,IID_PPV_ARGS(&resource));
        if (hr==E_OUTOFMEMORY && SUCCEEDED(device->GetDeviceRemovedReason()))
            throw Error("RESOURCE_EXHAUSTED","D3D12 allocation failed",
                {{"required_bytes",device->GetResourceAllocationInfo(0,1,&desc).SizeInBytes},
                 {"budget_bytes",data.value("memory_budget_bytes",UINT64(0))}});
        check(hr,"CreateCommittedResource");
    }
    void buffer(Resource& resource,UINT64 bytes,bool read=false) {
        if (resource && resource->GetDesc().Width>=bytes) return;
        D3D12_RESOURCE_DESC desc{D3D12_RESOURCE_DIMENSION_BUFFER,0,std::max<UINT64>(bytes,1),1,1,1,
            DXGI_FORMAT_UNKNOWN,{1,0},D3D12_TEXTURE_LAYOUT_ROW_MAJOR};
        create(resource,desc,read?D3D12_HEAP_TYPE_READBACK:D3D12_HEAP_TYPE_UPLOAD,
               read?D3D12_RESOURCE_STATE_COPY_DEST:D3D12_RESOURCE_STATE_GENERIC_READ);
    }
    void upload(Resource& dest,const void* ptr,UINT64 bytes,UINT64 minimum=1) {
        buffer(dest,std::max(minimum,bytes));
        if (!bytes) return;
        D3D12_RANGE noRead{};
        void* p=nullptr;
        check(dest->Map(0,&noRead,&p),"Map upload");
        std::memcpy(p,ptr,bytes);
        dest->Unmap(0,nullptr);
    }
    void transition(const Resource& r,D3D12_RESOURCE_STATES from,D3D12_RESOURCE_STATES to) {
        D3D12_RESOURCE_BARRIER b{};
        b.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
        b.Transition={r.Get(),D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,from,to};
        list->ResourceBarrier(1,&b);
    }
    D3D12_CPU_DESCRIPTOR_HANDLE handle(UINT i) {
        auto h=rtv->GetCPUDescriptorHandleForHeapStart();
        h.ptr+=i*device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_RTV);
        return h;
    }
    void resize(UINT w,UINT h,bool read) {
        if (width!=w || height!=h) {
            width=height=0;
            pixels.Reset();
            for (auto& t:targets) t.Reset();
            for (UINT i=0;i<6;++i) {
                D3D12_RESOURCE_DESC d{D3D12_RESOURCE_DIMENSION_TEXTURE2D,0,w,h,1,1,formats[i],{1,0},
                    D3D12_TEXTURE_LAYOUT_UNKNOWN,i==5?D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL:D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET};
                D3D12_CLEAR_VALUE clear{formats[i]};
                create(targets[i],d,D3D12_HEAP_TYPE_DEFAULT,i==5?D3D12_RESOURCE_STATE_DEPTH_WRITE:D3D12_RESOURCE_STATE_RENDER_TARGET,&clear);
                if (i==5) device->CreateDepthStencilView(targets[i].Get(),nullptr,dsv->GetCPUDescriptorHandleForHeapStart());
                else device->CreateRenderTargetView(targets[i].Get(),nullptr,handle(i));
            }
            width=w;
            height=h;
        }
        if (read && !pixels) {
            UINT64 base=0;
            for (UINT i=first_plane;i<end_plane;++i) {
                auto d=targets[i]->GetDesc();
                device->GetCopyableFootprints(&d,0,1,base,&layouts[i],nullptr,nullptr,nullptr);
                base=(base+UINT64(layouts[i].Footprint.RowPitch)*h+511)&~UINT64(511);
            }
            buffer(pixels,base,true);
        }
    }
    void assets(const Scene& s) {
        upload(instances,s.instances.data(),sizeof(Instance)*s.instances.size());
        upload(constants,&s.constants,sizeof(Constants),256);
        if (!asset.empty() && asset==s.asset_digest) return;
        asset.clear();
        upload(verts,s.vertices.data(),sizeof(Vertex)*s.vertices.size());
        upload(indices,s.indices.data(),sizeof(UINT)*s.indices.size());
        auto n=s.texture_size,count=s.texture_count;
        if (!n || !count || n>16384 || count>2048 || UINT64(n)*n*4*count!=s.rgba.size())
            throw Error("INVALID_ARGUMENT","Invalid D3D12 texture array");
        // 動態場景的頂點會隨玩家移動更新，未變的貼圖仍可沿用。
        if (s.asset_digest.empty() && texture && texture->GetDesc().Width==n &&
            texture->GetDesc().DepthOrArraySize==count && dynamic_rgba==s.rgba) return;
        dynamic_rgba.clear();
        D3D12_RESOURCE_DESC d{D3D12_RESOURCE_DIMENSION_TEXTURE2D,0,n,n,UINT16(count),1,formats[6],{1,0}};
        create(texture,d,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COPY_DEST);
        std::vector<D3D12_PLACED_SUBRESOURCE_FOOTPRINT> slices(count);
        UINT64 bytes{};
        device->GetCopyableFootprints(&d,0,count,0,slices.data(),nullptr,nullptr,&bytes);
        buffer(staging,bytes);
        D3D12_RANGE noRead{};
        void* base=nullptr;
        check(staging->Map(0,&noRead,&base),"Map texture staging");
        for (UINT i=0;i<count;++i)
            for (UINT y=0;y<n;++y)
                std::memcpy(static_cast<BYTE*>(base)+slices[i].Offset+UINT64(y)*slices[i].Footprint.RowPitch,
                            s.rgba.data()+(UINT64(i)*n+y)*n*4,n*4);
        staging->Unmap(0,nullptr);
        for (UINT i=0;i<count;++i) {
            D3D12_TEXTURE_COPY_LOCATION src{staging.Get(),D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT};
            src.PlacedFootprint=slices[i];
            D3D12_TEXTURE_COPY_LOCATION dest{texture.Get(),D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX};
            dest.SubresourceIndex=i;
            list->CopyTextureRegion(&dest,0,0,0,&src,nullptr);
        }
        transition(texture,D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);
        D3D12_SHADER_RESOURCE_VIEW_DESC view{};
        view.Format=d.Format;
        view.ViewDimension=D3D12_SRV_DIMENSION_TEXTURE2DARRAY;
        view.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
        view.Texture2DArray.ArraySize=count;
        view.Texture2DArray.MipLevels=1;
        device->CreateShaderResourceView(texture.Get(),&view,srv->GetCPUDescriptorHandleForHeapStart());
        ++texture_uploads;
    }
    void render_scene(const Scene& s,D3D12_GPU_VIRTUAL_ADDRESS sun_world=0,
                      D3D12_GPU_VIRTUAL_ADDRESS vertex_stream=0) {
        D3D12_VIEWPORT vp{0,0,float(width),float(height),0,1};
        D3D12_RECT rect{0,0,LONG(width),LONG(height)};
        list->RSSetViewports(1,&vp);
        list->RSSetScissorRects(1,&rect);
        auto color=handle(0),depth=dsv->GetCPUDescriptorHandleForHeapStart();
        list->OMSetRenderTargets(5,&color,TRUE,&depth);
        constexpr float zero[4]{};
        for (UINT i=0;i<5;++i) list->ClearRenderTargetView(handle(i),zero,0,nullptr);
        list->ClearDepthStencilView(depth,D3D12_CLEAR_FLAG_DEPTH,0,0,0,nullptr);
        list->SetGraphicsRootSignature(root.Get());
        ID3D12DescriptorHeap* heaps[]={srv.Get()};
        list->SetDescriptorHeaps(1,heaps);
        list->SetGraphicsRootConstantBufferView(0,constants->GetGPUVirtualAddress());
        list->SetGraphicsRootDescriptorTable(1,srv->GetGPUDescriptorHandleForHeapStart());
        if (sun_world) list->SetGraphicsRootShaderResourceView(2,sun_world);
        if (s.draws.empty()) return;
        D3D12_VERTEX_BUFFER_VIEW vb[]={
            {vertex_stream?vertex_stream:verts->GetGPUVirtualAddress(),UINT(s.vertices.size()*sizeof(Vertex)),sizeof(Vertex)},
            {instances->GetGPUVirtualAddress(),UINT(s.instances.size()*sizeof(Instance)),sizeof(Instance)}};
        D3D12_INDEX_BUFFER_VIEW ib{indices->GetGPUVirtualAddress(),UINT(s.indices.size()*sizeof(UINT)),DXGI_FORMAT_R32_UINT};
        list->IASetVertexBuffers(0,2,vb);
        list->IASetIndexBuffer(&ib);
        list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        for (auto& d:s.draws) list->DrawIndexedInstanced(d.index_count,d.instance_count,d.first_index,0,d.first_instance);
    }
    void copy_planes() {
        for (UINT i=first_plane;i<end_plane;++i) {
            D3D12_TEXTURE_COPY_LOCATION dst{pixels.Get(),D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT};
            dst.PlacedFootprint=layouts[i];
            D3D12_TEXTURE_COPY_LOCATION src{targets[i].Get(),D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX};
            transition(targets[i],D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_COPY_SOURCE);
            list->CopyTextureRegion(&dst,0,0,0,&src,nullptr);
            transition(targets[i],D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_RENDER_TARGET);
        }
    }
    void unpack(Frame& f) {
        std::string* planes[]={&f.scene_linear,&f.depth_m,&f.normal_world,&f.instance_id,&f.display_rgba};
        const UINT rows[]={8*width,4*width,8*width,4*width,4*width};
        for (UINT i=first_plane;i<end_plane;++i) planes[i]->resize(UINT64(rows[i])*height);
        void* p=nullptr;
        check(pixels->Map(0,nullptr,&p),"Map readback");
        for (UINT i=first_plane;i<end_plane;++i) {
            const auto* src=static_cast<const BYTE*>(p)+layouts[i].Offset;
            auto pitch=layouts[i].Footprint.RowPitch;
            if (pitch==rows[i]) std::memcpy(planes[i]->data(),src,planes[i]->size());
            else for (UINT y=0;y<height;++y)
                std::memcpy(planes[i]->data()+UINT64(y)*rows[i],src+UINT64(y)*pitch,rows[i]);
        }
        D3D12_RANGE noWrite{};
        pixels->Unmap(0,&noWrite);
    }
};
}
