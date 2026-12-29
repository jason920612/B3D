#include "api.hpp"
#include "host.hpp"
#include "platform.hpp"
#include <iostream>

using namespace b3d;

int main(int argc, char** argv) {
    Path root;
    bool worker = false, server = false;
    std::string id = "invalid";
    J out;
    try {
        for (int i = 1; i < argc; ++i) {
            std::string_view arg = argv[i];
            if (arg == "--root" && i + 1 < argc) root = argv[++i];
            else if (arg == "--worker") worker = true;
            else if (arg == "--host") server = true;
            else if (arg == "--registry") {
                std::cout << registry().dump() << '\n';
                return 0;
            } else throw Error("INVALID_ARGUMENT", "Usage: b3d-game --root <directory> or --registry");
        }
        if (root.empty()) throw Error("INVALID_ARGUMENT", "Missing --root");
        root = native_path(root);
        std::filesystem::create_directories(root);
        root = std::filesystem::canonical(root);
        if (server) return host(root);
        std::string line;
        std::getline(std::cin, line);
        auto q = parse_request(line);
        if (q.contains("request_id") && q.at("request_id").is_string() && q.at("request_id") != "")
            id = q.at("request_id");
        if (worker) {
            std::cout << worker_reply(root, q).dump(-1, ' ', true) << '\n';
            return 0;
        }
        out = J::parse(client(root, q.dump()));
    } catch (const Error& e) { out = failure(id, e); }
      catch (const J::exception&) { out = failure(id, Error("INVALID_ARGUMENT", "Expected one UTF-8 JSON request")); }
      catch (const std::exception&) { out = failure(id, Error("EXECUTION_FAILED", "Native client or workspace unavailable")); }
    std::cout << out.dump(-1, ' ', true, J::error_handler_t::replace) << '\n';
    return exit_code(out);
}
