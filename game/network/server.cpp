#include "transport.hpp"
#include <iostream>

namespace {
using namespace b3d;
J schema() {
    J operations = {
        {"game.net.start",{{"optional",{"listen","profile","seed","world_id","realtime","capacity",
                                        "dynamic_bodies","enable_npc","dock_enabled"}}}},
        {"game.net.join",{{"required",{"role"}},{"optional",{"player_id","handshake","auto_ack","watch_grant","benchmark_grant"}}}},
        {"game.net.benchmark",{{"required",{"connection_id","player_id","ticks"}}}},
        {"game.net.stream",{{"required",{"caller","authority_epoch","connection_id","ticks"}},
                            {"optional",{"delivery","prediction","bias_tick"}}}},
        {"game.net.watch",{{"required",{"connection_id","player_id","ticks"}}}},
        {"game.net.leave",{{"required",{"connection_id"}}}},
        {"game.net.inspect",{{"optional",{"connection_id","ack_baseline","resync","after_tick","fields","transfer_id","shot_tick"}}}},
        {"game.net.step",{{"optional",{"ticks","paused"}}}},
        {"game.net.stop",{{"optional",{"drain_ticks"}}}},
        {"game.net.transfer",{{"required",{"player_id","destination_instance_id"}},{"optional",{"phase"}},
                              {"required_options",{"idempotency_key"}}}},
        {"game.net.test",{{"required",{"scenario"}},{"optional",{"seed","profile"}}}},
        {"game.net.replay",{{"required",{"artifact_id"}}}},
        {"game.input.submit",{{"required",{"connection_id","player_id","input_seq","target_tick","actions"}},
                              {"optional",{"schema_version"}}}}
    };
#ifdef B3D_NET_CLIENT
    for(auto verb:{"start","stop","step","transfer","test","replay"})
        operations.erase(std::string("game.net.")+verb);
#elif defined(B3D_HAS_NPC) && defined(B3D_HAS_PLAY) && defined(B3D_HAS_PHYSICS)
    operations["game.crowd.simulate"]={{"required",{"ticks"}},{"optional",{"workers","seed"}},
                                        {"transport","local"}};
#endif
#ifndef B3D_NET_CLIENT
    operations["game.net.invite"]={{"required",{"player_id"}},{"optional",{"ttl_seconds"}}};
    for(auto op:{"game.net.invite_status","game.net.revoke"})
        operations[op]={{"required",{"grant_id"}}};
#endif
    for (auto& [op,fields] : operations.items()) {
        if (op == "game.crowd.simulate") continue;
        if (op == "game.net.start" || op == "game.net.test" || op == "game.net.replay") continue;
        for (const auto* field : {"caller","authority_epoch","endpoint"})
            if(op!="game.net.stream"||std::string_view(field)=="endpoint") fields["optional"].push_back(field);
    }
    J result={{"protocol","1.0"},{"transport","tcp.loopback"},{"targets","instance_id[]"},
              {"operations",operations}};
    result["player_link"]={{"default",false},{"transport","tcp.loopback"},{"authentication","M15 HMAC"},
        {"remote_requires","verified external encrypted tunnel to player_endpoint only"},
        {"grant_file","<grant_id>.json"},{"required",{"grant_id","endpoint","authority_epoch","caller","player_id"}},
        {"operations",{"game.net.join","game.input.submit","game.net.inspect","game.net.leave"}},
        {"max_ttl_seconds",1800},{"max_instances_per_grant",1}};
#if defined(_WIN32) && !defined(B3D_NET_CLIENT)
    result["tick_priority"]={{"environment","B3D_NET_TICK_BOOST"},{"enable","1"},
        {"default",false},{"scope","server_tick_threads"},{"inspect","game.net.inspect"}};
#endif
    return result;
}
}

#ifdef _WIN32
int wmain(int argc, wchar_t** argv) {
#else
int main(int argc, char** argv) {
#endif
    using namespace b3d;
    try {
        if (argc == 2) {
            auto arg = Path(argv[1]);
#ifdef B3D_NET_CLIENT
            if (arg == "--registry") std::cout << schema().dump() << '\n';
#else
            if (arg == "--registry") std::cout << registry().dump() << '\n';
#endif
            else if (arg == "--schema" || arg == "--capabilities") std::cout << schema().dump() << '\n';
            else return 2;
            return 0;
        }
#ifdef B3D_NET_CLIENT
        if (argc != 4 || Path(argv[1]) != "--root" || Path(argv[3]) != "--request") {
            std::cerr << "Usage: b3d-client --root <path> --request | --registry | --capabilities | --schema\n";
#else
        if (argc < 3 || argc > 5 || Path(argv[1]) != "--root") {
            std::cerr << "Usage: b3d-server --root <path> [--request] | --registry | --capabilities | --schema\n";
#endif
            return 2;
        }
        std::filesystem::create_directories(argv[2]);
        const auto root = std::filesystem::canonical(argv[2]);
        if (argc == 3) return network::run_server(root,"",0);
        if (argc == 4) {
            if (Path(argv[3]) != "--request") return 2;
            std::string line;
            std::getline(std::cin,line);
            J out;
            try {
                auto request = parse_request(line);
                const auto operation = request.value("operation","");
                if (!schema().at("operations").contains(operation))
                    throw Error("INVALID_ARGUMENT","Unknown dedicated server operation");
#ifdef B3D_NET_CLIENT
                auto& p=request.at("parameters");
                if (p.value("caller","owner")=="owner" || (operation!="game.net.join"&&!p.contains("connection_id")))
                    throw Error("PERMISSION_DENIED","Player caller and connection required");
#endif
                out = dispatch(root,request);
            } catch (const Error& e) {
                out = failure("invalid",e);
            } catch (const J::exception&) {
                out = failure("invalid",Error("INVALID_ARGUMENT","Expected one UTF-8 JSON request"));
            }
            std::cout << out.dump(-1,' ',true) << '\n';
            return exit_code(out);
        }
        const auto id = Path(argv[3]).string();
        const auto port = std::stoi(argv[4]);
        if (id.size() != 36 || id.find_first_not_of("0123456789abcdef-") != std::string::npos ||
            port < 0 || port > 65535) return 2;
        return network::run_server(root, id, port);
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 7;
    }
}
