#pragma once

#include "api.hpp"

namespace b3d {

Path native_path(const Path&);

// 鎖檔必須和可替換的內容檔分開。不同執行緒也要分別建立 FileLock。
// 故意保留鎖檔，避免等候者與後來者鎖住不同的檔案。
class FileLock final {
public:
    explicit FileLock(const Path& path);
    ~FileLock();
    FileLock(const FileLock&) = delete;
    FileLock& operator=(const FileLock&) = delete;
private:
    void* handle_;
};

bool file_exists(const Path&);
bool remove_file(const Path&);
std::string read_file(const Path&, std::size_t max_bytes);
bool cancellation_requested(const Path& root, const J& request);

} // namespace b3d
