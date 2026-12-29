#pragma once
#include "src/platform.hpp"
#include <bit>
#include <gdk-pixbuf/gdk-pixbuf.h>
#include <memory>

namespace b3d::lighting {
inline uint16_t half(double value) {
    return std::bit_cast<uint16_t>(static_cast<_Float16>(static_cast<float>(value)));
}

inline std::string png(const Path& path, int w, int h, std::string& bgra) {
    // The shared display plane uses WIC byte order. GdkPixbuf takes RGBA.
    if(w<=0 || h<=0 || bgra.size()!=size_t(w)*h*4)
        throw Error("INVALID_ARGUMENT","Invalid display plane dimensions");
    for(size_t offset=0;offset<bgra.size();offset+=4)
        std::swap(bgra[offset],bgra[offset+2]);
    std::unique_ptr<GdkPixbuf,decltype(&g_object_unref)> image(
        gdk_pixbuf_new_from_data(reinterpret_cast<guchar*>(bgra.data()),GDK_COLORSPACE_RGB,
                                 TRUE,8,w,h,4*w,nullptr,nullptr),g_object_unref);
    gchar* buffer=nullptr;
    gsize length=0;
    if(!image || !gdk_pixbuf_save_to_buffer(image.get(),&buffer,&length,"png",nullptr,nullptr))
        throw Error("EXECUTION_FAILED","Lighting PNG conversion failed");
    std::unique_ptr<gchar,decltype(&g_free)> storage(buffer,g_free);
    std::string bytes(storage.get(),length);
    atomic_write(path,bytes);
    return bytes;
}
}
