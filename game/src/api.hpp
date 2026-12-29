#pragma once
#include <nlohmann/json.hpp>
#include <filesystem>
#include <stdexcept>
#include <string>
#include <string_view>
#include <cstdint>
#include <functional>
namespace b3d {
using J = nlohmann::json;
using Path = std::filesystem::path;
using Tick = std::uint64_t;
struct Error : std::runtime_error {
    std::string code;
    J details;
    Error(std::string c, std::string msg, J d=J::object())
        : std::runtime_error(msg), code(std::move(c)), details(std::move(d)) {}
};
std::string sha256(std::string_view);
std::string uuid();
Path exe_path();
std::string read_file(const Path&);
void atomic_write(const Path&, std::string_view);
// FileLock(const Path&) in platform.hpp
std::string encode(const J&);
J decode(std::string_view);
J registry();
J module_lock(const std::string& candidate="counter.v1");
std::int64_t module_step(const J& lock, std::int64_t value, std::int64_t add=0);
J module_op(const Path& root, const J& request, J& state);
J initial_state(const J& parameters);
J advance(const J& state, const J& parameters);
std::string state_digest(const J& state);
void commit(const Path& root, const J& state);
J load(const Path& root, const std::string& instance);
J history(const Path& root, const std::string& instance, Tick tick);
J save_snapshot(const Path& root, const J& state);
J read_snapshot(const Path& root, const std::string& snapshot);
J replay(const Path& root, const J& request);
J execute_one(const Path& root, const J& request);
J supervise(const Path& root, const J& request);
J schedule(const Path& root, const J& request);
J worker_reply(const Path& root, const J& request);
J dispatch(const Path& root, const J& request);
J parse_request(const std::string& input);
int exit_code(const J& response);
J failure(const std::string& id, const Error& error);
}
