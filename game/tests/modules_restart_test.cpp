#include "api.hpp"
#include "modules.hpp"
#include <windows.h>
#include <iostream>
#include <memory>

namespace {
using namespace b3d;
using Handle=std::unique_ptr<void,decltype(&CloseHandle)>;

void require(bool ok,const char* reason) {
    if (!ok) throw std::runtime_error(reason);
}

struct Sandbox {
    Path path=std::filesystem::temp_directory_path()/("b3d-restart-"+uuid());
    Sandbox() { require(std::filesystem::create_directory(path),"Isolated directory unavailable"); }
    ~Sandbox() {
        std::error_code ec;
        std::filesystem::remove_all(path,ec);
    }
};

J prepare(const Path& root, J& state) {
    const auto plan=module_op(root,{{"operation","game.module.plan"},
        {"parameters",{{"candidate","counter.v2"}}}},state);
    return module_op(root,{{"operation","game.module.apply"},
        {"parameters",{{"plan_id",plan.at("plan_id")}}}},state);
}

void child(const Path& root,const std::wstring& operation,const wchar_t* signal) {
    auto state=load(root,"alpha");
    if (operation==L"missing") {
        // This executable copy has only v1. A lock requiring v2 must never
        // silently select it, even though the interface is compatible.
        try {
            validate_module(state.at("module_lock"));
        } catch (const Error& e) {
            require(e.code=="CAPABILITY_UNAVAILABLE" &&
                    e.details.at("required_digest")==state.at("module_lock").at("digest"),
                    "Missing module did not name its exact digest");
            atomic_write(root/"missing.json",e.details.dump());
            return;
        }
        throw std::runtime_error("Accepted a missing module");
    }
    validate_module(state.at("module_lock"));
    if (operation==L"read") {
        const auto next=b3d::advance(state,J::object());
        atomic_write(root/"read.json",J{{"state_digest",state_digest(state)},
            {"candidate",state.at("module_lock").at("candidate")},{"next",next.at("counter")},
            {"cursor",state.at("input_cursor")},{"events",state.at("event_cursor")}}.dump());
        return;
    }
    prepare(root,state);
    if (operation==L"after") commit(root,state);
    Handle event(OpenEventW(EVENT_MODIFY_STATE,FALSE,signal),CloseHandle);
    require(event && SetEvent(event.get()),"Failed to announce crash boundary");
    Sleep(30000);
    throw std::runtime_error("Controller did not interrupt worker");
}

DWORD run(const Path& exe,const Path& root,const std::wstring& op,bool interrupt=false) {
    const auto token=uuid();
    const auto signal=L"Local\\b3d-restart-"+std::wstring(token.begin(),token.end());
    Handle event(CreateEventW(nullptr,TRUE,FALSE,signal.c_str()),CloseHandle);
    require(bool(event),"Test event unavailable");
    auto line=L"\""+exe.wstring()+L"\" \""+root.wstring()+L"\" "+op+L" "+signal;
    STARTUPINFOW si{};
    si.cb=sizeof(si);
    PROCESS_INFORMATION pi{};
    require(CreateProcessW(exe.c_str(),line.data(),nullptr,nullptr,FALSE,CREATE_NO_WINDOW,
                           nullptr,root.c_str(),&si,&pi)!=FALSE,"Test process unavailable");
    Handle proc(pi.hProcess,CloseHandle);
    Handle thread(pi.hThread,CloseHandle);
    const HANDLE handles[]={event.get(),proc.get()};
    const auto wait=WaitForMultipleObjects(2,handles,FALSE,20000);
    if (wait!=WAIT_OBJECT_0+1) {
        require(TerminateProcess(proc.get(),73)!=FALSE,"Cannot terminate test worker");
        require(WaitForSingleObject(proc.get(),5000)==WAIT_OBJECT_0,"Test worker did not exit");
    }
    DWORD code{};
    require(GetExitCodeProcess(proc.get(),&code)!=FALSE,"No worker result");
    require(interrupt ? wait==WAIT_OBJECT_0 && code==73 : wait==WAIT_OBJECT_0+1 && code==0,
            "Worker missed interruption boundary or failed to restart");
    return pi.dwProcessId;
}

void exercise(J& report) {
    Sandbox temp;
    const auto root=temp.path;
    const auto exe=exe_path();
    auto original=initial_state({{"fixture","counter"},{"seed",19}});
    original.update({{"instance_id","alpha"},{"world_id","port"},{"generation",1},
                     {"revision","counter-v1"},{"status","running"}});
    commit(root,original);
    original=b3d::advance(original,{{"inputs",J::array({{{"tick",1},{"source","ai"},
        {"sequence",1},{"target","counter"},{"add",7}}})}});
    require(original.at("counter")==8,"Wrong pre-switch state");
    commit(root,original);
    auto snapshot=save_snapshot(root,original);
    report["snapshot"]=snapshot;
    auto switched=original;
    prepare(root,switched);
    for (bool after : {false,true}) {
        const auto stage=after?"after":"before";
        const auto interrupted=run(exe,root,after?L"after":L"before",true);
        const auto restarted=run(exe,root,L"read");
        const auto check=J::parse(read_file(root/"read.json"));
        const auto& expected=after?switched:original;
        require(load(root,"alpha")==expected && check.at("state_digest")==state_digest(expected) &&
            check.at("next")== (after?10:9) && check.at("cursor")==original.at("input_cursor") &&
            check.at("events")==original.at("event_cursor"),"Mixed lock/state after interruption");
        report[stage]={{"terminated_pid",interrupted},{"restart_pid",restarted},{"read",check}};
    }
    auto copy=root/"isolated";
    std::filesystem::create_directory(copy);
    std::filesystem::copy_file(exe,copy/exe.filename());
    std::filesystem::copy_file(exe.parent_path()/"b3d_counter_v1.dll",copy/"b3d_counter_v1.dll");
    run(copy/exe.filename(),root,L"missing");
    report["missing"]=J::parse(read_file(root/"missing.json"));
    auto rollback=read_snapshot(root,snapshot.at("snapshot_id").get<std::string>());
    require(rollback==original,"Rollback snapshot was overwritten");
    rollback.update({{"instance_id","rollback"},{"parent_instance_id","alpha"},
                     {"parent_generation",1},{"generation",2},{"fork_tick",1},{"start_tick",1}});
    commit(root,rollback);
    rollback=b3d::advance(load(root,"rollback"),J::object());
    commit(root,rollback);
    require(load(root,"rollback").at("counter")==9 && load(root,"alpha")==switched,
            "Rollback did not preserve both timelines");
    report["rollback"]={{"instance_id","rollback"},{"counter",rollback.at("counter")},
                        {"digest",state_digest(rollback)},{"original_intact",true}};
}
}

int wmain(int argc,wchar_t* argv[]) {
    b3d::J report={{"case","M06-A07"},{"ok",false}};
    try {
        if (argc==4) {
            child(argv[1],argv[2],argv[3]);
            return 0;
        }
        exercise(report);
        report["ok"]=true;
    } catch (const std::exception& e) {
        report["error"]=e.what();
    }
    std::cout << report.dump() << '\n';
    return report.at("ok").get<bool>()?0:1;
}
