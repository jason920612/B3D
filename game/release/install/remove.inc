// Included in install.cpp's private namespace. An interrupted removal is replayable
// only from its exact receipt and last journal, never from a directory name alone.
#ifndef _WIN32
// Linux lacks unlink-by-handle. Isolate the exact entry within its pinned parent
// before deleting. Never overwrite a newly created name on the rollback path.
void unlink_owned(const Path& path, int fd, bool folder) {
    struct Parent {
        int fd;
        ~Parent() { if (fd >= 0) ::close(fd); }
    } parent{::open(path.parent_path().c_str(),O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC | O_RDONLY)};
    const auto leaf = path.filename().native();
    const auto temp = ".removing-" + uuid();
    struct stat opened{};
    auto same = [&](const S& name) {
        struct stat entry{};
        return ::fstatat(parent.fd,name.c_str(),&entry,AT_SYMLINK_NOFOLLOW) == 0 &&
               entry.st_dev == opened.st_dev && entry.st_ino == opened.st_ino &&
               (folder || (entry.st_nlink == 1 && ::fcntl(fd,F_GETLEASE) == F_WRLCK));
    };
    check(parent.fd >= 0 && ::fstat(fd,&opened) == 0 && same(leaf) &&
          ::renameat2(parent.fd,leaf.c_str(),parent.fd,temp.c_str(),RENAME_NOREPLACE) == 0,
          "Changed or busy member", "PERMISSION_DENIED");
    if (!same(temp) || ::unlinkat(parent.fd,temp.c_str(),folder ? AT_REMOVEDIR : 0) != 0) {
        ::renameat2(parent.fd,temp.c_str(),parent.fd,leaf.c_str(),RENAME_NOREPLACE);
        throw Error("PERMISSION_DENIED","Isolated entry changed or busy",{{"isolated",temp}});
    }
}
#endif

// For deletion, keep the exclusive file handle/lease until the directory entry
// is removed. A preflight inventory alone cannot protect a subsequent unlink.
J inspect_member(const Path& path, bool folder, const J* delete_if_matching = nullptr) {
    reject_link(path);
    check(folder ? fs::is_directory(path) :
          (fs::is_regular_file(path) && fs::hard_link_count(path) == 1),
          "Unrecognized installation member", "PERMISSION_DENIED");
#ifdef _WIN32
    HANDLE handle = CreateFileW(native_path(path).c_str(), FILE_READ_ATTRIBUTES | (folder ? 0 : GENERIC_READ)
        | (delete_if_matching ? DELETE : 0),
        folder && !delete_if_matching ? FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE : 0,
        nullptr, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS, nullptr);
    if (handle == INVALID_HANDLE_VALUE) {
        const auto err = GetLastError();
        throw Error(err == ERROR_SHARING_VIOLATION ? "REVISION_CONFLICT" : "PERMISSION_DENIED",
                    "Cannot establish exclusive file access");
    }
    struct Closer { HANDLE handle; ~Closer() { CloseHandle(handle); } } close{handle};
    BY_HANDLE_FILE_INFORMATION info{};
    bool ok = GetFileInformationByHandle(handle,&info);
    check(ok && !(info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) &&
          (folder || info.nNumberOfLinks == 1) &&
          (info.nFileIndexLow || info.nFileIndexHigh), "Unknown file identity", "PERMISSION_DENIED");
    J id = J::array({info.dwVolumeSerialNumber,info.nFileIndexHigh,info.nFileIndexLow,
                     info.ftCreationTime.dwHighDateTime,info.ftCreationTime.dwLowDateTime});
    if (!folder) id.push_back({info.ftLastWriteTime.dwHighDateTime,info.ftLastWriteTime.dwLowDateTime,
                              info.nFileSizeHigh,info.nFileSizeLow});
    if (delete_if_matching) {
        FILE_DISPOSITION_INFO disposition{TRUE};
        check(id == *delete_if_matching && SetFileInformationByHandle(handle,FileDispositionInfo,
              &disposition,sizeof(disposition)), "Changed or busy member", "PERMISSION_DENIED");
    }
#else
    struct stat info{};
    check(::lstat(path.c_str(),&info) == 0 && info.st_uid == ::geteuid() &&
          (folder ? S_ISDIR(info.st_mode) : S_ISREG(info.st_mode)),
          "Unknown owner or type", "PERMISSION_DENIED");
    J id = J::array({info.st_dev,info.st_ino,info.st_mode});
    if (folder && delete_if_matching) {
        struct Folder {
            int fd;
            ~Folder() { if (fd >= 0) ::close(fd); }
        } opened{::open(path.c_str(),O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW | O_RDONLY)};
        struct stat st{};
        check(id == *delete_if_matching && opened.fd >= 0 && ::fstat(opened.fd,&st) == 0 &&
              st.st_dev == info.st_dev && st.st_ino == info.st_ino,
              "Directory changed", "PERMISSION_DENIED");
        unlink_owned(path,opened.fd,true);
    } else if (!folder) {
        // A write lease is refused while another process has this inode open or mapped.
        // A filesystem without lease support must not be treated as proof of inactivity.
        int fd = ::open(path.c_str(),O_RDWR | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
        check(fd >= 0, "Cannot check installation member", "PERMISSION_DENIED");
        struct Closer {
            int fd;
            void (*previous)(int);
            ~Closer() { ::close(fd); if (previous != SIG_ERR) ::signal(SIGIO,previous); }
        } close{fd,::signal(SIGIO,SIG_IGN)};
        if (close.previous == SIG_ERR || ::fcntl(fd,F_SETLEASE,F_WRLCK) != 0)
            throw Error(errno == EAGAIN ? "REVISION_CONFLICT" : "PERMISSION_DENIED",
                        "Cannot establish exclusive file access");
        struct stat opened{};
        check(::fstat(fd,&opened) == 0 && opened.st_dev == info.st_dev && opened.st_ino == info.st_ino &&
              opened.st_nlink == 1 && opened.st_ctim.tv_sec == info.st_ctim.tv_sec &&
              opened.st_ctim.tv_nsec == info.st_ctim.tv_nsec, "Member changed", "PERMISSION_DENIED");
        id.push_back({info.st_ctim.tv_sec,info.st_ctim.tv_nsec});
        if (delete_if_matching) {
            check(id == *delete_if_matching, "Changed member", "PERMISSION_DENIED");
            unlink_owned(path,fd,false);
        }
    }
#endif
    return id;
}

J root_proof(const Path& root) {
    return {{"path",utf8(root)},{"parent",inspect_member(root.parent_path(),true)},
            {"storage",inspect_member(root,true)}};
}

J inventory(const Path& dir, const J& m) {
    J ids = J::object();
    ids[""] = inspect_member(dir,true);
    ids["manifest.json"] = inspect_member(member(dir,"manifest.json"),false);
    for (const auto& f : m.at("files")) {
        auto name = string(f.at("path"));
        auto file = member(dir,name);
        ids[name] = inspect_member(file,false);
        for (auto parent = file.parent_path(); parent != dir; parent = parent.parent_path()) {
            auto key = utf8(parent.lexically_relative(dir));
            if (ids.contains(key)) break;
            ids[key] = inspect_member(parent,true);
        }
    }
    for (const auto& entry : fs::recursive_directory_iterator(dir)) {
        reject_link(entry.path());
        check(ids.contains(utf8(entry.path().lexically_relative(dir))),
              "Directory contains unmanaged content","PERMISSION_DENIED");
    }
    return ids;
}

void remove_owned(const Path& dir, const J& info, const J& m, const J& ids) {
    std::set<Path> folders;
    auto erase = [&](const S& name, const S& hash) {
        auto path = member(dir,name);
        check(inspect_member(dir,true) == ids.at("") && sha256(read_file(path)) == hash,
              "Changed file", "PERMISSION_DENIED");
        inspect_member(path,false,&ids.at(name));
    };
    for (const auto& f : m.at("files")) {
        auto name = string(f.at("path"));
        auto path = member(dir,name);
        erase(name,digest(f.at("sha256")));
        fault("removing");
        for (auto parent = path.parent_path(); parent != dir; parent = parent.parent_path())
            folders.insert(parent);
    }
    for (auto it = folders.rbegin(); it != folders.rend(); ++it) {
        auto name = utf8(it->lexically_relative(dir));
        inspect_member(member(dir,name),true,&ids.at(name));
    }
    erase("manifest.json",digest(info.at("manifest_digest")));
    inspect_member(dir,true,&ids.at(""));
}

J finish_remove(const Path& root, const J& state, const J& receipt, const S& release) {
    auto skipped = [](const S& why) { return J{{"status","not_attempted"},{"reason",why}}; };
    if (!receipt.contains("removal")) return skipped("no_ownership_record");
    const auto& pending = receipt.at("removal");
    if (!pending.contains("root") || pending.at("root") != root_proof(root))
        return skipped("root_mismatch");
    auto log = member(root,"journal.json");
    if (state.at("transaction") != receipt.at("transaction") || !file_exists(log))
        return skipped("no_current_transaction");
    auto journal = parse(read_file(log));
    if (!journal.is_array() || journal.empty()) return skipped("no_current_transaction");
    const J last = journal.back();
    auto stage = string(last.at("stage"));
    if (last.at("transaction") != receipt.at("transaction") || last.at("release_id") != release ||
        last.at("operation") != "game.install.remove" || receipt.at("current") != state.at("current"))
        return skipped("journal_mismatch");
    if (stage == "confirmed") return skipped("already_confirmed");
    if (stage == "cleanup_started" || stage == "cleanup_incomplete")
        return skipped("cleanup_interrupted_manual_review");
    if (stage != "verified" && stage != "switched" && stage != "cleanup_retained")
        return skipped("unknown_stage");

    auto finish = [&](bool removed, const S& why) {
        J result{{"status",removed ? "removed" : "retained"},{"reason",why}};
        auto event = last;
        event["stage"] = removed ? "confirmed" : why == "cleanup_incomplete" ? "cleanup_incomplete" : "cleanup_retained";
        event["cleanup"] = result;
        event["time_ms"] = std::chrono::duration_cast<std::chrono::milliseconds>(
            std::chrono::system_clock::now().time_since_epoch()).count();
        if (stage == "cleanup_retained" || journal.back().at("stage") == "cleanup_started") journal.back() = event;
        else journal.push_back(event);
        atomic_write(log,journal.dump());
        return result;
    };

    const auto& info = pending.at("info");
    if (pending.at("release_id") != release || info.at("platform") != platform ||
        state.at("versions").contains(release) || state.at("current") == release)
        return finish(false,"still_registered_or_mismatched");
    for (const auto& v : state.at("versions"))
        if (v.at("directory") == info.at("directory")) return finish(false,"directory_in_use");
    S reason = "unverified_directory";
    try {
        const auto dir = version_dir(root,info);
        bool exact = false;
        for (const auto& entry : fs::directory_iterator(root))
            if (entry.path().filename().native() == dir.filename().native()) exact = true;
        if (!exact) return finish(false,"directory_name_mismatch");
        for (const auto& v : state.at("versions"))
            if (fs::equivalent(dir,version_dir(root,v))) return finish(false,"directory_in_use");
        reason = "active_or_unverifiable_reference";
        if (in_use(dir)) return finish(false,reason);
        reason = "changed_or_unmanaged_content";
        auto m = manifest(dir,info);
        verify(dir,m);
        reason = "unverified_identity_or_reference";
        auto ids = inventory(dir,m);
        if (sha256(ids.dump()) != digest(pending.at("identity")))
            return finish(false,"identity_changed");
        reason = "active_or_unverifiable_reference";
        if (in_use(dir)) return finish(false,reason);
        reason = "cleanup_incomplete";
        J started = last;
        started["stage"] = "cleanup_started";
        started.erase("cleanup");
        journal.push_back(started);
        atomic_write(log,journal.dump());
        remove_owned(dir,info,m,ids);
    } catch (const Error& error) {
        if (error.code == "REVISION_CONFLICT" && reason != "cleanup_incomplete") reason = "active_reference";
        return finish(false,reason);
    } catch (const std::exception&) {
        return finish(false,reason);
    }
    return finish(true,"verified_unreferenced");
}
