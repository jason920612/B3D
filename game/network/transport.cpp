#include "transport.hpp"
#include "module.hpp"
#include "live.hpp"
#include "streams.hpp"
#include "replication.hpp"
#include "endpoint.hpp"
#include "player_link.hpp"
#include "src/platform.hpp"
#include <array>
#include <charconv>
#include <chrono>
#include <future>
#include <iostream>
#include <mutex>
#include <optional>
#include <thread>
#include <vector>
#ifdef _WIN32
#include <winsock2.h>
#include <windows.h>
#include <bcrypt.h>
#else
#include <arpa/inet.h>
#include <fcntl.h>
#include <netinet/tcp.h>
#include <openssl/hmac.h>
#include <spawn.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
extern char** environ;
#endif
#include "src/fixed_rate.hpp"
#include "tick_priority.hpp"

namespace b3d::network {
namespace {
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
constexpr unsigned max_request = 1024*1024;
constexpr unsigned max_response = 32*1024*1024;
#ifdef _WIN32
using FD = SOCKET;
constexpr auto invalid = INVALID_SOCKET;
constexpr int flags = 0;
void close_fd(FD fd) { closesocket(fd); }
auto process_id() { return GetCurrentProcessId(); }
struct Sockets {
    Sockets() {
        WSADATA w{};
        if (WSAStartup(MAKEWORD(2,2), &w)) throw Error("CAPABILITY_UNAVAILABLE","Winsock unavailable");
    }
    ~Sockets() { WSACleanup(); }
};
#else
using FD = int;
constexpr auto invalid = -1;
constexpr int flags = MSG_NOSIGNAL;
void close_fd(FD fd) { close(fd); }
auto process_id() { return getpid(); }
struct Sockets {};
#endif

// Keep this lock separate from the atomically published endpoint. A stale
// endpoint file cannot keep the next authority from taking over after a crash.
class Authority {
#ifdef _WIN32
    HANDLE file = INVALID_HANDLE_VALUE;
#else
    int file = -1;
#endif
public:
    bool acquired = false;
    Authority(const Authority&) = delete;
    explicit Authority(const Path& path) {
#ifdef _WIN32
        file = CreateFileW(path.c_str(), GENERIC_READ|GENERIC_WRITE, 0, nullptr, OPEN_ALWAYS,
                           FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
        if (file == INVALID_HANDLE_VALUE && GetLastError() != ERROR_SHARING_VIOLATION)
            throw Error("PERMISSION_DENIED","Cannot lock server directory");
        acquired = file != INVALID_HANDLE_VALUE;
#else
        file = open(path.c_str(), O_CREAT|O_RDWR|O_CLOEXEC|O_NOFOLLOW, 0600);
        if (file < 0) throw Error("PERMISSION_DENIED","Cannot open server lock");
        acquired = flock(file, LOCK_EX|LOCK_NB) == 0;
        if (!acquired && errno != EWOULDBLOCK) {
            close(file);
            throw Error("PERMISSION_DENIED","Cannot lock server directory");
        }
#endif
    }
    ~Authority() {
#ifdef _WIN32
        if (acquired) CloseHandle(file);
#else
        close(file);
#endif
    }
};

std::string mac(const std::string& key, const std::string& message) {
    std::array<unsigned char,32> bytes{};
#ifdef _WIN32
    struct Provider {
        BCRYPT_ALG_HANDLE alg{};
        Provider() {
            if (BCryptOpenAlgorithmProvider(&alg,BCRYPT_SHA256_ALGORITHM,nullptr,BCRYPT_ALG_HANDLE_HMAC_FLAG)<0)
                throw Error("CAPABILITY_UNAVAILABLE","HMAC unavailable");
        }
        ~Provider() {BCryptCloseAlgorithmProvider(alg,0);}
    };
    static const Provider provider;
    auto ptr = [](const std::string& s){ return reinterpret_cast<PUCHAR>(const_cast<char*>(s.data())); };
    auto status = BCryptHash(provider.alg, ptr(key), static_cast<ULONG>(key.size()), ptr(message),
                             static_cast<ULONG>(message.size()), bytes.data(), static_cast<ULONG>(bytes.size()));
    if (status < 0)
#else
    if (!HMAC(EVP_sha256(), key.data(), static_cast<int>(key.size()),
              reinterpret_cast<const unsigned char*>(message.data()), message.size(), bytes.data(), nullptr))
#endif
        throw Error("CAPABILITY_UNAVAILABLE","Cannot authenticate game message");
    constexpr char digits[] = "0123456789abcdef";
    std::string result;
    for (auto byte : bytes) {
        result.push_back(digits[byte >> 4]);
        result.push_back(digits[byte & 15]);
    }
    return result;
}
void verify_mac(std::string_view actual, std::string_view expected) {
    if (actual.size() != expected.size()) throw Error("PERMISSION_DENIED","Invalid game credential");
    unsigned diff = 0;
    for (std::size_t i = 0; i < actual.size(); ++i) diff |= actual[i] ^ expected[i];
    if (diff) throw Error("PERMISSION_DENIED","Invalid game credential");
}
int port_of(const std::string& address) {
    if (!address.starts_with("127.0.0.1:"))
        throw Error("PERMISSION_DENIED","Only IPv4 loopback is enabled");
    int port{};
    auto end = address.data()+address.size();
    auto parsed = std::from_chars(address.data()+10, end, port);
    if (parsed.ec != std::errc{} || parsed.ptr != end || port < 0 || port > 65535)
        throw Error("INVALID_ARGUMENT","Expected 127.0.0.1:port");
    return port;
}
sockaddr_in local(int port) {
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    address.sin_port = htons(static_cast<unsigned short>(port));
    return address;
}
struct Socket {
    FD fd;
    Socket(const Socket&) = delete;
    Socket(Socket&& other) noexcept : fd(other.fd) { other.fd = invalid; }
    explicit Socket(FD handle = socket(AF_INET,SOCK_STREAM,0)) : fd(handle) {
        if (fd == invalid) throw Error("RESOURCE_EXHAUSTED","TCP socket unavailable");
    }
    ~Socket() { if (fd != invalid) close_fd(fd); }
    void timeout(unsigned seconds) const {
        // Keep short application frames independent of delayed ACKs.
        int no_delay = 1;
        if (setsockopt(fd,IPPROTO_TCP,TCP_NODELAY,reinterpret_cast<const char*>(&no_delay),sizeof(no_delay)))
            throw Error("CAPABILITY_UNAVAILABLE","Cannot configure TCP latency");
#ifdef _WIN32
        DWORD limit = seconds*1000;
#else
        timeval limit{static_cast<long>(seconds),0};
#endif
        for (auto option : {SO_RCVTIMEO,SO_SNDTIMEO})
            if (setsockopt(fd,SOL_SOCKET,option,reinterpret_cast<const char*>(&limit),sizeof(limit)))
                throw Error("CAPABILITY_UNAVAILABLE","Cannot limit socket I/O");
    }
    void io(void* buffer, int count, bool sending) const {
        auto p = static_cast<char*>(buffer);
        auto deadline = Clock::now()+15s;
        while (count > 0) {
            if (Clock::now() >= deadline) throw Error("WAIT_TIMEOUT","Game frame timeout");
            const auto n = sending ? send(fd,p,count,flags) : recv(fd,p,count,0);
            if (n <= 0) throw Error("WORKER_LOST","Game transport interrupted");
            count -= static_cast<int>(n);
            p += n;
        }
    }
    void write(std::string msg) const {
        if (msg.size() > max_response+64) throw Error("RESOURCE_EXHAUSTED","Game frame too large");
        auto length = htonl(static_cast<std::uint32_t>(msg.size()));
        msg.insert(0,reinterpret_cast<const char*>(&length),4);
        io(msg.data(),static_cast<int>(msg.size()),true);
    }
    std::string read(unsigned limit) const {
        std::uint32_t header{};
        io(&header,4,false);
        const auto size = ntohl(header);
        if (!size || size > limit) throw Error("RESOURCE_EXHAUSTED","Invalid game frame size");
        std::string payload(size,'\0');
        io(payload.data(),static_cast<int>(size),false);
        return payload;
    }
    void sign(const std::string& key,const std::string& label,const std::string& payload) const {
        write(mac(key,label+payload)+payload);
    }
    std::string authenticated(const std::string& key,const std::string& label,unsigned limit) const {
        auto msg = read(limit+64);
        if (msg.size() <= 64) throw Error("PERMISSION_DENIED","Unauthenticated game message");
        auto body = msg.substr(64);
        verify_mac(std::string_view(msg).substr(0,64),mac(key,label+body));
        return body;
    }
};

std::string bind_local(Socket& listener,int port) {
#ifdef _WIN32
    int exclusive = 1;
    if (setsockopt(listener.fd,SOL_SOCKET,SO_EXCLUSIVEADDRUSE,
                   reinterpret_cast<const char*>(&exclusive),sizeof(exclusive)))
        throw Error("CAPABILITY_UNAVAILABLE","Cannot reserve exclusive port");
    int size = sizeof(sockaddr_in);
#else
    if (listener.fd >= FD_SETSIZE) throw Error("RESOURCE_EXHAUSTED","Too many descriptors");
    socklen_t size = sizeof(sockaddr_in);
#endif
    auto addr = local(port);
    auto address = reinterpret_cast<sockaddr*>(&addr);
    if (bind(listener.fd,address,size) || listen(listener.fd,32) ||
        getsockname(listener.fd,address,&size))
        throw Error("RESOURCE_EXHAUSTED","Cannot bind game server");
    return "127.0.0.1:"+std::to_string(ntohs(addr.sin_port));
}

void launch(const Path& root, const std::string& id, int port) {
#ifdef _WIN32
    auto exe = (exe_path().parent_path() / "b3d-server.exe").wstring();
    auto cmd = L"\"" + exe + L"\" --root \"" + (root/L".").wstring() + L"\" " +
               std::wstring(id.begin(),id.end()) + L" " + std::to_wstring(port);
    STARTUPINFOW si{};
    si.cb = sizeof(si);
    PROCESS_INFORMATION pi{};
    if (!CreateProcessW(exe.c_str(),cmd.data(),nullptr,nullptr,FALSE,
                        DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,nullptr,nullptr,&si,&pi))
        throw Error("CAPABILITY_UNAVAILABLE","Cannot launch b3d-server.exe",{{"win32",GetLastError()}});
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
#else
    auto exe = (exe_path().parent_path()/"b3d-server").string();
    std::string args[]{exe,"--root",root.string(),id,std::to_string(port)};
    char* argv[]{args[0].data(),args[1].data(),args[2].data(),args[3].data(),args[4].data(),nullptr};
    pid_t pid{};
    posix_spawn_file_actions_t io{};
    if (posix_spawn_file_actions_init(&io)) throw Error("RESOURCE_EXHAUSTED","Cannot prepare launch");
    auto failed = posix_spawn_file_actions_addopen(&io,0,"/dev/null",O_RDONLY,0) ||
                  posix_spawn_file_actions_addopen(&io,1,"/dev/null",O_WRONLY,0) ||
                  posix_spawn_file_actions_addopen(&io,2,"/dev/null",O_WRONLY,0) ||
                  posix_spawn(&pid,exe.c_str(),&io,nullptr,argv,environ);
    posix_spawn_file_actions_destroy(&io);
    if (failed) throw Error("CAPABILITY_UNAVAILABLE","Cannot launch b3d-server");
    std::thread([pid] { while (waitpid(pid,nullptr,0) < 0 && errno == EINTR) {} }).detach();
#endif
}

J discover(const Path& root,const J& q) {
    const auto dir = root/"network", record = dir/"endpoint.json";
    const bool start = q.at("operation") == "game.net.start";
    const auto& params = q.at("parameters");
    if (!start) {
        if (!file_exists(record)) throw Error("NOT_FOUND","No server for this workspace");
        return J::parse(read_file(record,4096));
    }
    if (params.value("caller","owner") != "owner")
        throw Error("PERMISSION_DENIED","Server start requires local owner");
    const int port = port_of(params.value("listen","127.0.0.1:0"));
    FileLock guard(dir/"launch.lock");
    {
        Authority check(dir/"authority.lock");
        if (!check.acquired) {
            if (!file_exists(record)) throw Error("WAIT_TIMEOUT","Server is changing authority");
            auto active = J::parse(read_file(record,4096));
            if (port && port_of(active.at("endpoint")) != port)
                throw Error("REVISION_CONFLICT","Server already uses another port");
            return active;
        }
    }
    const auto id = uuid();
    const auto failure_path = dir/("failed-"+id);
    launch(root,id,port);
    const auto deadline = Clock::now()+10s;
    while (Clock::now() < deadline) {
        if (file_exists(failure_path)) {
            auto failure = J::parse(read_file(failure_path,4096));
            remove_file(failure_path);
            throw Error(failure.at("code"),failure.at("message"));
        }
        if (file_exists(record)) {
            auto active = J::parse(read_file(record,4096));
            if (active.at("launch_id") == id) return active;
        }
        std::this_thread::sleep_for(10ms);
    }
    throw Error("WAIT_TIMEOUT","No readiness notification from b3d-server");
}

struct Server {
    Path root;
    const std::string epoch = uuid();
    const std::string key = uuid()+uuid();
    std::mutex guard;
    endpoint::Grants grants;
    std::map<std::string,player::Invitation> players;
    std::shared_ptr<Socket> player_listener;
    std::string player_address;
    bool started = false, shutdown = false;

    explicit Server(Path path) : root(std::move(path)) {}
    player::Invitation& lookup(const std::string& id) {
        auto it=players.find(id);
        player::permit(!shutdown && it!=players.end() && !it->second.left);
        player::check(it->second.grant,id);
        return it->second;
    }
    void reap() {
        bool live=false;
        auto now=endpoint::now_seconds();
        for(auto it=players.begin();it!=players.end();) {
            auto& entry=it->second;
            if(shutdown || entry.grant.at("expires_at").get<std::int64_t>()<=now) {
                if(shutdown) entry.retire();
                else entry.disconnect(root,epoch);
                it=players.erase(it);
            } else {
                live|=!entry.left;
                ++it;
            }
        }
        if(!live) player_listener.reset();
    }
    J manage(const J& request,const std::string& op) {
        auto& p=request.at("parameters");
        player::permit(request.at("targets").size()==1 && p.value("authority_epoch",epoch)==epoch);
        for(const auto& [name,value]:p.items()) {
            if(name=="caller" || name=="authority_epoch" || name=="endpoint") continue;
            if(op=="game.net.invite" ? name=="player_id" || name=="ttl_seconds" : name=="grant_id") continue;
            throw Error("INVALID_ARGUMENT","Unexpected invitation field");
        }
        auto instance=request.at("targets").at(0).get<std::string>();
        reap();
        J item;
        if(op=="game.net.invite") {
            auto name=p.at("player_id").get<std::string>();
            if(name.empty() || name.size()>96 || name=="owner" || name.find('\0')!=std::string::npos ||
               (p.contains("ttl_seconds") && !p.at("ttl_seconds").is_number_integer()))
                throw Error("INVALID_ARGUMENT","Expected player ID and integer TTL");
            auto ttl=p.value("ttl_seconds",std::int64_t{300});
            if(ttl<1 || ttl>1800) throw Error("INVALID_ARGUMENT","Expected 1 to 1800 seconds");
            if(players.size()>=128) throw Error("RESOURCE_EXHAUSTED","Invitation limit");
            for(const auto& [id,entry]:players)
                if(!entry.left && entry.grant.at("instance_id")==instance && entry.grant.at("player_id")==name)
                    throw Error("REVISION_CONFLICT","Player already invited");
            auto world=serve(root,request,epoch,true).at("items").at(0);
            auto id=uuid();
            auto file=root/"network"/"players"/(id+".json");
            J grant={{"kind","player.v1"},{"grant_id",id},{"instance_id",instance},{"player_id",name},
                     {"caller","player:"+name},{"authority_epoch",epoch},{"expires_at",endpoint::now_seconds()+ttl},
                     {"handshake",world.at("handshake")},{"build",world.at("build")},{"key",uuid()+uuid()}};
            if(!player_listener) {
                auto socket=std::make_shared<Socket>();
                player_address=bind_local(*socket,0);
                player_listener=std::move(socket);
            }
            atomic_write(file,grant.dump());
            auto& entry=players.emplace(id,player::Invitation{std::move(grant),file,{}}).first->second;
            item=entry.status();
            item["player_endpoint"]=player_address;
        } else {
            auto it=players.find(p.at("grant_id").get<std::string>());
            player::permit(it!=players.end() && it->second.grant.at("instance_id")==instance);
            item=it->second.status();
            if(op=="game.net.revoke") {
                it->second.disconnect(root,epoch);
                players.erase(it);
                item["revoked"]=true;
            }
        }
        return {{"items",J::array({item})},{"shutdown",false}};
    }
    J process(const J& request,std::shared_ptr<Subscription>& subscription,live::Handle& channel,bool local_access) {
        std::lock_guard lock(guard);
        if (shutdown) throw Error("WORKER_LOST","Server stopped accepting input");
        const auto op = request.at("operation").get<std::string>();
        if (op == "game.net.pulse" || (!op.starts_with("game.net.") && op != "game.input.submit"))
            throw Error("PERMISSION_DENIED","Operation not exposed by game server");
        if (!started && op != "game.net.start") throw Error("WAIT_TIMEOUT","Server is starting");
        const auto& p=request.at("parameters");
        const bool admin = local_access && p.value("caller","owner") == "owner";
        if(op=="game.net.invite" || op=="game.net.revoke" || op=="game.net.invite_status") {
            player::permit(admin);
            return manage(request,op);
        }
        if (!admin && (op == "game.net.start" || op == "game.net.stop" || op == "game.net.step" ||
                       op == "game.net.transfer" || op == "game.net.test" || op == "game.net.replay"))
            throw Error("PERMISSION_DENIED","Server management requires local owner");
        if(op=="game.net.stream"&&request.at("targets").size()!=1)
            throw Error("INVALID_ARGUMENT","One connection per stream");
        auto result = serve(root,request,epoch,admin);
        if(op=="game.net.stream") channel=live::open(p,result.at("items")[0]);
        if(op=="game.net.watch" || op=="game.net.benchmark") {
            if(request.at("targets").size()!=1) throw Error("INVALID_ARGUMENT","One player per watch stream");
            subscription=subscribe(p.at("connection_id"),p.at("ticks"),request.at("targets").at(0),
                                   p.at("player_id"),op=="game.net.benchmark");
        }
        if(op=="game.net.join"&&(p.value("watch_grant",false)||p.value("benchmark_grant",false))) {
            for(auto& item:result.at("items")) if(!item.contains("error"))
                grants.issue(root,epoch,item.at("instance_id"),p.at("caller"),
                             item.at("player_id"),item.at("connection_id"),p.value("benchmark_grant",false));
        }
        if(op=="game.net.leave") grants.revoke(p.at("connection_id"));
        if(op=="game.net.stop") for(const auto& item:result.at("items"))
            if(item.contains("checkpoint")) for(auto it=players.begin();it!=players.end();) {
                if(it->second.grant.at("instance_id")!=item.at("instance_id")) { ++it; continue; }
                it->second.retire();
                it=players.erase(it);
            }
        started = true;
        shutdown = result.value("shutdown",false);
        if(shutdown) grants.clear();
        return result;
    }
    void handle(Socket peer,bool player_only) {
        try {
            peer.timeout(3);
            const auto selector=peer.read(64);
            const bool local_access=!player_only && selector=="local";
            J grant;
            if(!local_access) {
                std::lock_guard lock(guard);
                grant=player_only?lookup(selector).grant:grants.lookup(selector);
            }
            const std::string signing_key=local_access?key:grant.at("key").get<std::string>();
            const auto nonce = uuid();
            peer.sign(signing_key,"server:",nonce);
            const auto request = peer.authenticated(signing_key,"request:"+nonce,player_only?65536:max_request);
            J reply;
            std::shared_ptr<Subscription> subscription;
            live::Handle channel;
            try {
                const auto q=parse_request(request);
                if(player_only) {
                    std::lock_guard lock(guard);
                    // Recheck after authentication under the same guard as revoke and stop.
                    reply={{"result",lookup(selector).run(root,epoch,q)}};
                } else {
                    if(!local_access) endpoint::validate(grant,q);
                    reply = {{"result",process(q,subscription,channel,local_access)}};
                }
            } catch (const Error& e) {
                reply = player_only?failure("rpc",Error(e.code,"Player request refused",
                    e.details.contains("differences")?e.details:J::object())):failure("rpc",e);
            } catch (const J::exception&) {
                reply = failure("rpc",Error("INVALID_ARGUMENT","Invalid game message"));
            } catch (const std::exception&) {
                reply = failure("rpc",Error("EXECUTION_FAILED","Game server error"));
            }
            auto body = reply.dump();
            if (body.size() > max_response)
                body = failure("rpc",Error("RESOURCE_EXHAUSTED","Reduce game reply size")).dump();
            peer.sign(signing_key,"response:"+nonce,body);
            if(channel) {
                Tick sent=0;
                auto transmit=[&](Tick t,const std::string& payload){
                    peer.sign(signing_key,"live:"+nonce+":"+std::to_string(t),payload);
                    sent=t;
                };
                try {
                    live::send(channel,transmit,[&](Tick t){
                        return peer.authenticated(signing_key,"ack:"+nonce+":"+std::to_string(t),512);
                    });
                } catch(const Error& e) {
                    transmit(sent?sent+1:reply.at("result").at("items")[0].at("tick").get<Tick>()+1,
                             J{{"error",e.code}}.dump());
                }
            }
            if(subscription) {
                Tick received=0,tick=0;
                auto receive=[&] {
                    if(!subscription->inputs || received==subscription->target_ticks || received>tick+refill) return;
                    const Tick n=std::min(received?refill:lead,subscription->target_ticks-received);
                    auto wire=peer.authenticated(signing_key,"inputs:"+nonce+":"+std::to_string(received),80);
                    subscription->inputs->accept(wire,n);
                    received+=n;
                };
                receive();
                for(Tick index=0;;++index) {
                    auto bytes=subscription->next(tick);
                    if(bytes.empty()) break;
                    peer.sign(signing_key,"stream:"+nonce+":"+std::to_string(index),bytes);
                    if(tick==subscription->target_ticks) break;
                    receive();
                }
            }
        } catch (const std::exception&) {
            // Never replay a committed command if its reply could not be delivered.
        }
    }
    void loop(const Socket& listener, bool foreground) {
        std::vector<std::future<void>> peers, player_peers;
        const auto origin = Clock::now();
        // Socket accept and fixed-step scheduling have independent waits.
        std::jthread ticker([&](std::stop_token stop) {
            timing::FixedRate60 clock(origin);
            J pulse = {{"operation","game.net.pulse"},{"timer",clock.backend()}};
            try {
                for(Tick cycle=1;!stop.stop_requested();++cycle) {
                    timing_policy::Scope priority(0);
                    const auto due=clock.wait(cycle);
                    std::lock_guard lock(guard);
                    if(shutdown) break;
                    pulse["due_ns"] = std::chrono::duration_cast<std::chrono::nanoseconds>(
                        due.time_since_epoch()).count();
                    if (started && serve(root,pulse,epoch,true).value("shutdown",false)) {
                        shutdown = true;
                        break;
                    }
                }
            } catch(const std::exception&) {
                std::lock_guard lock(guard);
                shutdown=true;
            }
        });
        while (true) {
            std::shared_ptr<Socket> link;
            {
                std::lock_guard lock(guard);
                reap();
                link=player_listener;
                if(shutdown||(!foreground&&!started&&Clock::now()>origin+15s)) {
                    shutdown=true;
                    close_subscriptions();
                    break;
                }
            }
            std::erase_if(peers,[](auto& job){ return job.wait_for(0ms) == std::future_status::ready; });
            std::erase_if(player_peers,[](auto& job){ return job.wait_for(0ms) == std::future_status::ready; });
            timeval tv{0,20000};
            fd_set read_set;
            FD_ZERO(&read_set);
            FD_SET(listener.fd,&read_set);
            if(link) FD_SET(link->fd,&read_set);
#ifdef _WIN32
            constexpr int nfds = 0;
#else
            const int nfds = std::max(listener.fd,link?link->fd:listener.fd)+1;
#endif
            if (select(nfds,&read_set,nullptr,nullptr,&tv) > 0) {
                auto accept_one=[&](const Socket& source,auto& jobs,bool player_only) {
                    if(!FD_ISSET(source.fd,&read_set)) return;
                    const auto fd = accept(source.fd,nullptr,nullptr);
                    if (fd == invalid) return;
                    Socket peer(fd);
                    if (jobs.size() < 32)
                        jobs.push_back(std::async(std::launch::async,&Server::handle,this,std::move(peer),player_only));
                };
                accept_one(listener,peers,false);
                if(link) accept_one(*link,player_peers,true);
            }
        }
    }
};
} // namespace

J transport(const Path& root,const J& request) {
    [[maybe_unused]] Sockets runtime;
    const auto& p=request.at("parameters");
    const bool benchmark=request.at("operation")=="game.net.benchmark";
    const bool watch=benchmark || request.at("operation")=="game.net.watch";
    const bool linked=player::delegated(request);
    const bool delegated=linked || (watch && p.contains("endpoint") && !file_exists(root/"network"/"endpoint.json"));
    const auto record = linked?player::load(root,p.at("grant_id")):
                        delegated?endpoint::load(root,p.at("connection_id")):discover(root,request);
    if(linked) player::validate(record,request);
    else if(delegated) endpoint::validate(record,request);
    const auto key = record.at("key").get<std::string>();
    const auto endpoint = (delegated?p:record).at("endpoint").get<std::string>();
    if (request.at("parameters").value("endpoint",endpoint) != endpoint)
        throw Error("REVISION_CONFLICT","Endpoint does not match workspace authority");
    auto body = request.dump();
    if (body.size() > max_request) throw Error("RESOURCE_EXHAUSTED","Game request too large");
    auto addr = local(port_of(endpoint));
    Socket socket;
    socket.timeout((watch||request.at("operation")=="game.net.stream")?65:15);
    if (connect(socket.fd,reinterpret_cast<sockaddr*>(&addr),sizeof(addr)))
        throw Error("WORKER_LOST","No active authority. Restart with game.net.start");
    socket.write(delegated?p.at(linked?"grant_id":"connection_id").get<std::string>():"local");
    const auto nonce = socket.authenticated(key,"server:",36);
    socket.sign(key,"request:"+nonce,body);
    const auto reply = J::parse(socket.authenticated(key,"response:"+nonce,max_response));
    if (reply.contains("error")) {
        const auto& e = reply.at("error");
        throw Error(e.at("code"),e.at("message"),e.at("details"));
    }
    auto result = reply.at("result");
    result["endpoint"] = endpoint;
    result["authority_epoch"] = record.at("authority_epoch");
    if(!delegated) result["server_pid"] = record.at("pid");
    if(request.at("operation")=="game.net.stream") {
        live::receive(result.at("items")[0],p,[&](Tick t) {
            return socket.authenticated(key,"live:"+nonce+":"+std::to_string(t),max_response);
        },[&](Tick t,const std::string& ack) {
            socket.sign(key,"ack:"+nonce+":"+std::to_string(t),ack);
        });
    }
    if(watch) {
        auto& item=result.at("items").at(0);
        Tick target=p.at("ticks"),last=0,count=0,bytes=0;
        J client;
        InputStats submitted;
        auto submit=[&] {
            if(!benchmark || submitted.count==target || submitted.count>last+refill) return;
            const Tick n=std::min(submitted.count?refill:lead,target-submitted.count);
            const auto player=p.at("player_id").get<std::string>();
            std::string wire=std::to_string(submitted.count+1)+":";
            for(Tick i=0;i<n;++i)
                wire+=((submitted.count+i)/45+(player.at(1)-'0'))%2==0?'+':'-';
            socket.sign(key,"inputs:"+nonce+":"+std::to_string(submitted.count),wire);
            submitted.record(n,wire.size());
        };
        submit();
        while(last<target) {
            auto wire=socket.authenticated(key,"stream:"+nonce+":"+std::to_string(count),max_response);
            const Tick tick=apply_stream(client,J::parse(wire));
            if(client.at("view").at("instance_id")!=item.at("instance_id"))
                throw Error("REVISION_CONFLICT","Invalid watch snapshot");
            if(tick<=last || tick%3!=0 || tick>target) throw Error("REVISION_CONFLICT","Unexpected watch tick");
            bytes+=wire.size();
            last=tick;
            ++count;
            submit();
        }
        if(benchmark) item["inputs"]=submitted.report();
        item.update({{"frames",count},{"down_bytes",bytes},{"last_tick",last},{"skipped",last/3-count},
                     {"player_id",p.at("player_id")},{"baseline_id",client.at("baseline_id")}});
    }
    if (result.value("shutdown",false)) {
        const auto deadline = Clock::now()+5s;
        while (Clock::now() < deadline) {
            Authority check(root/"network"/"authority.lock");
            if (check.acquired) break;
            std::this_thread::sleep_for(10ms);
        }
    }
    return result;
}

int run_server(const Path& root,const std::string& id,int port) {
    const auto dir = root/"network", record = dir/"endpoint.json";
    std::filesystem::create_directories(dir);
    bool ready = false;
    try {
        [[maybe_unused]] Sockets runtime;
        Authority authority(dir/"authority.lock");
        if (!authority.acquired) throw Error("REVISION_CONFLICT","Server already active");
        Server server(root);
        Socket listener;
        const auto endpoint = bind_local(listener,port);
        J info = {{"launch_id",id},{"endpoint",endpoint},{"authority_epoch",server.epoch},
                  {"pid",process_id()},{"key",server.key},{"selector_version",1}};
        atomic_write(record,info.dump());
        ready = true;
        if (id.empty()) {
            info.erase("key");
            std::cout << info.dump() << std::endl;
        }
        server.loop(listener,id.empty());
        remove_file(record);
        return 0;
    } catch (const Error& e) {
        if (!ready && !id.empty())
            atomic_write(dir/("failed-"+id),J{{"code",e.code},{"message",e.what()}}.dump());
        throw;
    }
}
} // namespace b3d::network
