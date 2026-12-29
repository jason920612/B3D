#include "platform.hpp"
#include "process.hpp"
#include <windows.h>
#include <future>
#include <iostream>
#include <stdexcept>

using namespace b3d;

static void check(bool ok, const char* reason) {
    if (!ok) throw std::runtime_error(reason);
}

static J wait_for(const Path& file) {
    const auto until = GetTickCount64() + 45000;
    while (!file_exists(file)) {
        if (GetTickCount64() >= until) throw std::runtime_error("worker did not reach barrier");
        Sleep(5);
    }
    return J::parse(read_file(file));
}

// 僅測試用的程序入口。先讓正式執行流程落盤，再故意延後回覆給監護者。
static int worker(const Path& root) {
    std::string line;
    std::getline(std::cin, line);
    auto request = J::parse(line);
    auto mode = request.value("_test", "");
    request.erase("_test");
    if (mode == "stale") {
        std::cout << read_file(root / "saved.reply") << '\n';
        return 0;
    }
    if (mode == "timeout") Sleep(30000);
    auto signal_ready = [&] {
        atomic_write(root / (mode + ".ready"),
                     J{{"pid", GetCurrentProcessId()}, {"lease_id", request.at("_lease").at("id")}}.dump());
        wait_for(root / "continue");
    };
    // 乙已獲派，但等甲被回收後才推進，驗證它能以原租約繼續執行。
    if (mode == "step") signal_ready();
    auto reply = worker_reply(root, request);
    if (mode == "save") {
        if (!reply.at("ok").get<bool>()) {
            std::cerr << reply << '\n';
            return 2;
        }
        atomic_write(root / "saved.reply", reply.dump());
        signal_ready();
    }
    std::cout << reply.dump(-1, ' ', true) << '\n';
    return 0;
}

static J command(const std::string& op, const std::string& target, J params = J::object()) {
    return {{"protocol", "1.0"}, {"workspace", "m6"}, {"branch", "main"},
            {"request_id", uuid()}, {"operation", "game." + op},
            {"targets", J::array({target})}, {"parameters", params}, {"_timeout_ms", 90000}};
}

static J expect_loss(const Path& root, const J& request) {
    try {
        supervise(root, request);
    } catch (const Error& e) {
        if (e.code != "WORKER_LOST") throw;
        check(e.details.at("lease_revoked").get<bool>(), "lost worker still owns lease");
        return e.details;
    }
    throw std::runtime_error("lost worker accepted");
}

static void test(const Path& root) {
    const auto create = command("runtime.create", "island", {{"fixture", "counter"}, {"seed", 7}});
    const auto a = supervise(root, create).at("instance_id").get<std::string>();
    const auto b = supervise(root, command("runtime.create", "bay", create.at("parameters")))
                     .at("instance_id").get<std::string>();
    auto first = supervise(root, command("runtime.step", a, {{"expected_tick", 0}, {"ticks", 60}}));
    check(first.at("tick") == 60, "first world failed to advance");

    auto save = command("snapshot.save", a);
    save["_test"] = "save";
    auto step = command("runtime.step", b, {{"expected_tick", 0}, {"ticks", 120}});
    step["_test"] = "step";
    auto result_a = std::async(std::launch::async, [&] { return expect_loss(root, save); });
    auto result_b = std::async(std::launch::async, [&] { return supervise(root, step); });

    const auto saved = wait_for(root / "save.ready");
    const auto stepped = wait_for(root / "step.ready");
    check(saved["pid"] != stepped["pid"], "shared process");
    const auto late = wait_for(root / "saved.reply");
    const auto snapshot = read_snapshot(root, late.at("item").at("snapshot_id").get<std::string>());
    check(snapshot.at("tick") == 60, "save was not durable");
    const auto proc = OpenProcess(PROCESS_TERMINATE, FALSE, saved.at("pid").get<DWORD>());
    check(proc != nullptr, "cannot open test worker");
    const BOOL stopped = TerminateProcess(proc, 87);
    CloseHandle(proc);
    check(stopped != FALSE, "cannot stop test worker");
    const auto lost = result_a.get();
    check(lost.at("lease_id") == saved.at("lease_id"), "wrong lost lease");
    check(lost.at("recovery").at("last_tick") == 60, "incorrect recovery boundary");
    check(lost.at("recovery").at("digest") == first.at("digest"), "saved state drift");
    atomic_write(root / "continue", "true");
    const auto unaffected = result_b.get();
    check(unaffected.at("tick") == 120 && unaffected.at("worker_pid") == stepped.at("pid") &&
          unaffected.at("lease_id") == stepped.at("lease_id"),
          "other worker interrupted");

    auto stale = command("snapshot.save", a);
    stale["_test"] = "stale";
    const auto rejected = expect_loss(root, stale);
    check(rejected.at("reason") == "stale_lease" &&
          rejected.at("rejected_lease_id") == lost.at("lease_id"), "late response was not fenced");
    auto timeout = command("runtime.step", a, {{"expected_tick", 60}, {"ticks", 1}});
    timeout["_test"] = "timeout";
    timeout["_timeout_ms"] = 200;
    const auto expired = expect_loss(root, timeout);
    check(expired.at("recovery").at("last_tick") == 60, "timed-out tick committed");
    check(expired.at("recovery").at("unconfirmed_range") == J::array({61, 61}),
          "incorrect unconfirmed range");

    const auto recovered = supervise(root, command("runtime.inspect", a));
    check(recovered.at("digest") == first.at("digest"), "recovered a different state");
    const auto resumed = supervise(root, command("runtime.step", a, {{"expected_tick", 60}, {"ticks", 1}}));
    check(resumed.at("tick") == 61 && resumed.at("counter") == 61, "post-recovery step failed");
    check(resumed.at("lease_id") != lost.at("lease_id"), "reused stale lease");
    auto intact = supervise(root, command("runtime.inspect", b));
    check(intact.at("digest") == unaffected.at("digest") && intact.at("counter") == 120,
          "other world rolled back");
    std::cout << J{{"case", "M06-A08"}, {"ok", true}, {"before", first}, {"lost", lost},
                   {"snapshot_id", late.at("item").at("snapshot_id")}, {"other_before", stepped},
                   {"stale", rejected}, {"timeout", expired}, {"recovered", recovered},
                   {"resumed", resumed}, {"other", unaffected}}.dump() << '\n';
}

int wmain(int argc, wchar_t** argv) {
    try {
        if (argc == 4 && std::wstring_view(argv[1]) == L"--worker") return worker(argv[3]);
        const Path root = std::filesystem::temp_directory_path() / ("b3d process " + uuid());
        check(std::filesystem::create_directory(root), "temporary directory already exists");
        test(root);
        std::filesystem::remove_all(root);
        return 0;
    } catch (const Error& e) {
        std::cerr << e.code << " " << e.what() << " " << e.details << '\n';
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
    }
    return 1;
}
