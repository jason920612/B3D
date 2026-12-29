#include "module.hpp"
#include "trace.hpp"
#include "save.hpp"
#include "island.hpp"
#include "frame.hpp"
#include "entry.hpp"
#include "assets/loader.hpp"
#ifdef B3D_HAS_EFFECTS
#include "effects/module.hpp"
#endif
#include <iostream>
#include <charconv>
using namespace b3d;
using namespace b3d::play;

#ifdef _WIN32
int wmain(int argc,wchar_t** argv) {
#else
int main(int argc,char** argv) {
#endif
    try {
        if(argc==4&&Path(argv[1])=="--migrate-save") {
            std::cout<<migrate_save(Path(argv[2]),Path(argv[3])).dump()<<'\n';
            return 0;
        }
        PlayerOptions options;
        J p={{"mode","windowed"}};
        J dock_options=J::object();
        bool dock=false, through_set=false, snapshot=false;
        Path root,trace,replay,content,load_path;
        std::string instance,world;
        bool list_worlds=false;
        Tick budget=36000;
        for(int i=1;i<argc;++i) {
            auto flag=Path(argv[i]).string();
            auto value=[&] {
                if(++i>=argc) throw Error("INVALID_ARGUMENT","Expected option value",{{"flag",flag}});
                return Path(argv[i]);
            };
            if(flag=="--capabilities"||flag=="--schema"||flag=="capabilities"||flag=="schema"||flag=="--help") {
                std::cout<<J{{"scenario_id","island.relight"},{"schema_version",1},{"tick_hz",60},
                    {"island",island_content().at("metadata")},{"save_format","island.save.2"},{"readable_save_formats",{"island.save.1","island.save.2"}},
                    {"backends",player_backends()},{"capture_format","bmp"},
                    {"snapshot",{{"requires",{"--root","--instance","--capture"}},
                                 {"advances_tick",false},{"hud",false},{"frames",1}}},
                    {"sun_shadows",{{"modes",{"off","auto","dxr"}},{"default","off"},{"backend","d3d12"},
                        {"compiled",PlayerOptions::dxr_compiled},{"requires",{"DXR 1.1","SM 6.5"}},{"windowed_only",true}}},
                    {"point_lights",{{"unit","cd"},{"limit",4},{"near_radius_m",.1},{"ground_probe_z_m",0}}},
#ifdef B3D_HAS_EFFECTS
                    {"dock",{{"compiled",true},{"enable","--dock"},{"weather","rain"},
                             {"--dock-view",{"player","side","split"}},{"--dock-visuals",{"on","off"}},
                             {"--particles",{{"min",0},{"max",65536},{"default",512}}},
                             {"--dock-slots",{{"min",0},{"max",64},{"default",64}}},
                             {"--dock-measure","trace duration_us"},
                             {"--dock-audit","cross-check each dock system in a separate state copy"},
                             {"--dock-record-through",{{"min",1},{"max",36000},{"default",600}}},
                             {"--dock-record",{{"new_directory",true},{"format","bmp"},{"stride_ticks",4},{"through_tick",600}}}}},
#else
                    {"dock",{{"compiled",false}}},
#endif
                    {"package_worlds",{{"list","--list-worlds"},{"select","--world"},{"default","entry_world_id"},
                        {"gameplay_world_id","island"},{"content","M8 scene, authored lights and interactive doors"}}},
                    {"modes",{"windowed","headless"}},{"flags",{"--headless","--trace","--replay","--ticks","--seed","--world","--list-worlds","--content","--save","--load",
                        "--migrate-save","--backend","--frames","--capture","--capture-tick","--sun-shadows",
                        "--snapshot","--root","--instance"
#ifdef B3D_HAS_EFFECTS
                        ,"--dock","--dock-view","--dock-visuals","--particles","--dock-slots","--dock-measure","--dock-record","--dock-record-through","--dock-audit"
#endif
                    }},
                    {"controls",{"WASD","mouse","Space","E","Esc","F5","F9",
#ifdef _WIN32
                      "XInput"
#else
                      "SDL2"
#endif
                    }}}.dump()<<'\n';
                return 0;
            }
            if(flag=="--headless") p["mode"]="headless";
            else if(flag=="--snapshot") snapshot=true;
            else if(flag=="--dock") dock=true;
            else if(flag=="--dock-measure") dock_options["measure_effects"]=true;
            else if(flag=="--dock-audit") dock_options["dock_audit"]=true;
            else if(flag=="--dock-record") options.dock_record=std::filesystem::absolute(value());
            else if(flag=="--dock-view") {
                options.dock_view=value().string();
                if(options.dock_view!="player"&&options.dock_view!="side"&&options.dock_view!="split")
                    throw Error("INVALID_ARGUMENT","Expected --dock-view player, side or split");
            }
            else if(flag=="--dock-visuals") {
                auto setting=value().string();
                if(setting!="on"&&setting!="off") throw Error("INVALID_ARGUMENT","Expected --dock-visuals on or off");
                dock_options["dock_visuals"]=setting=="on";
            }
            else if(flag=="--backend") options.backend=value().string();
            else if(flag=="--sun-shadows") {
                options.sun_shadows=value().string();
                if(options.sun_shadows!="off"&&options.sun_shadows!="auto"&&options.sun_shadows!="dxr")
                    throw Error("INVALID_ARGUMENT","Expected --sun-shadows off, auto or dxr");
            }
            else if(flag=="--capture") options.capture_path=std::filesystem::absolute(value());
            else if(flag=="--root") root=value();
            else if(flag=="--instance") instance=value().string();
            else if(flag=="--trace") trace=value();
            else if(flag=="--replay") replay=value();
            else if(flag=="--list-worlds") list_worlds=true;
            else if(flag=="--world") {
                if(!world.empty()) throw Error("INVALID_ARGUMENT","Choose one package world");
                world=entry::utf8(value());
                if(world.empty()) throw Error("INVALID_ARGUMENT","Missing world ID");
            }
            else if(flag=="--content") {
                content=value();
                if(content.empty()) throw Error("INVALID_ARGUMENT","Missing content path");
            }
            else if(flag=="--save") save_slot=std::filesystem::absolute(value());
            else if(flag=="--load") load_path=std::filesystem::absolute(value());
            else if(flag=="--ticks"||flag=="--seed"||flag=="--frames"||flag=="--capture-tick"||
                    flag=="--particles"||flag=="--dock-slots"||flag=="--dock-record-through") {
                auto text=value().string();
                Tick n{};
                auto [end,err]=std::from_chars(text.data(),text.data()+text.size(),n);
                if(err!=std::errc()||end!=text.data()+text.size()) throw Error("INVALID_ARGUMENT","Expected unsigned integer");
                if(flag=="--frames") {
                    if(!n||n>36000) throw Error("INVALID_ARGUMENT","Expected 1..36000 frames");
                    options.frame_limit=n;
                } else if(flag=="--dock-record-through") {
                    if(!n||n>36000) throw Error("INVALID_ARGUMENT","Expected recording end tick in 1..36000");
                    options.record_through=n;
                    through_set=true;
                } else if(flag=="--capture-tick") options.capture_tick=n;
                else if(flag=="--particles"||flag=="--dock-slots") {
                    if(n>(flag=="--particles"?65536u:64u))
                        throw Error("INVALID_ARGUMENT","Dock budget out of range",{{"flag",flag}});
                    dock_options[flag=="--particles"?"particle_budget":"dock_slots"]=n;
                } else if(flag=="--ticks") budget=n; else p["seed"]=n;
            } else if(flag!="--json") throw Error("INVALID_ARGUMENT","Unknown player option",{{"flag",flag}});
        }
        if(list_worlds) {
            for(int i=1;i<argc;++i) if(Path(argv[i])!="--list-worlds"&&Path(argv[i])!="--json")
                throw Error("INVALID_ARGUMENT","Listing worlds does not start a game");
            std::cout<<entry::resolve("",true).listing.dump()<<'\n';
            return 0;
        }
        if(root.empty()!=instance.empty()||!budget||budget>36000)
            throw Error("INVALID_ARGUMENT","Invalid instance or budget");
        if((!world.empty()&&(!content.empty()||!load_path.empty()||!root.empty()||!replay.empty()))||
           (!load_path.empty()&&(!content.empty()||!replay.empty()))||
           (!root.empty()&&(!load_path.empty()||!save_slot.empty()||!replay.empty()||!content.empty())))
            throw Error("INVALID_ARGUMENT","Choose a single source for the game");
        bool dock_camera=options.dock_view!="player"||!options.dock_record.empty();
        if((dock||dock_camera||!dock_options.empty())&&!root.empty())
            throw Error("INVALID_ARGUMENT","Dock settings are per standalone player");
        if(dock&&(!replay.empty()||!load_path.empty()))
            throw Error("INVALID_ARGUMENT","A saved session or trace already specifies its scenario");
        if(options.capture_tick&&options.capture_path.empty())
            throw Error("INVALID_ARGUMENT","--capture-tick requires --capture");
        if(through_set&&options.dock_record.empty())
            throw Error("INVALID_ARGUMENT","--dock-record-through requires --dock-record");
        if(dock) {p["weather"]="rain";p["dock_enabled"]=true;}
        if(snapshot) {
            if(root.empty()||options.capture_path.empty()||options.frame_limit||!trace.empty()||
               options.sun_shadows!="off")
                throw Error("INVALID_ARGUMENT","Snapshot needs --root --instance --capture and no simulation or window options");
            // Resolve the atomically published session's pinned content once,
            // even if the world head changes while the GPU is drawing.
            const auto state=read_session(root,instance);
            if(options.capture_tick&&options.capture_tick!=state.at("tick"))
                throw Error("REVISION_CONFLICT","Snapshot tick changed",{{"tick",state.at("tick")}});
            auto scene=island_scene(state);
            if(state.at("manifest_digest")!="builtin") {
                const auto asset=assets::load(root,state.at("manifest_digest"));
                if(asset.at("world_id")!=state.at("world_id"))
                    throw Error("REVISION_CONFLICT","Manifest belongs to another world");
                merge_island_asset(scene,state,asset);
            }
            constexpr int width=960,height=540;
            std::vector<uint32_t> pixels(width*height);
            PlayerFrame painter(options);
            painter.draw(pixels.data(),width,height,scene,state);
            painter.capture(pixels.data(),width,height,state);
            auto renderer=painter.report();
            renderer.at("capture")["hud"]=false;
            std::cout<<J{{"instance_id",state.at("instance_id")},{"tick",state.at("tick")},
                         {"manifest_digest",state.at("manifest_digest")},{"camera",scene.at("camera")},
                         {"renderer",std::move(renderer)}}.dump()<<'\n';
            return 0;
        }
        entry::Selection selection;
        if(root.empty()&&content.empty()&&load_path.empty()&&replay.empty())
            selection=entry::resolve(world,false);
        auto s=root.empty()?create_session(p):read_session(root,instance);
        if(!load_path.empty()) load_game(s,load_path);
        if(dock) s["dock_showcase"]=true;
        if(dock_camera) dock_options["require_dock"]=true;
        if(!replay.empty()) s["dock_replay_options"]=dock_options;
        else if(root.empty()) prepare_dock(s,dock_options);
        if(!root.empty()) trace=root/"play"/s.at("trace").get<std::string>();
        // Keep single-world embedded games byte-compatible with earlier island traces.
        if(!selection.scene.is_null()||(!selection.world.is_null()&&selection.listing.at("worlds").size()>1))
            s["package_world"]=selection.world;
        if(!content.empty()||!selection.scene.is_null()) {
            J asset;
            if(!content.empty()) {
                auto data=read_file(content);
                asset=J::parse(data);
                s["manifest_digest"]=sha256(data);
            } else {
                asset=std::move(selection.scene);
                s["manifest_digest"]=selection.world.at("content_sha256");
            }
            for(auto key:{"nodes","meshes","materials","textures"})
                if(!asset.contains(key)||!asset.at(key).is_object()) throw Error("INVALID_ARGUMENT","Malformed island asset");
            bind_island_asset(s,asset);
            s["content"]=std::move(asset);
        }
        if(s.at("mode")=="headless"&&(dock_camera||options.frame_limit||!options.capture_path.empty()||
                                      options.backend!="auto"||options.sun_shadows!="off"))
            throw Error("INVALID_ARGUMENT","Window rendering options require windowed mode");
        if(options.sun_shadows=="dxr"&&(!PlayerOptions::dxr_compiled||
           (options.backend!="auto"&&options.backend!="d3d12")))
            throw Error("CAPABILITY_UNAVAILABLE","DXR sun shadows require the D3D12 player backend",
                        {{"backend",options.backend},{"compiled",PlayerOptions::dxr_compiled}});
        if(options.frame_limit&&!replay.empty()) throw Error("INVALID_ARGUMENT","Replay requires the complete input track");
        if(!options.frame_limit&&!options.capture_path.empty()&&replay.empty()&&!options.capture_tick) options.frame_limit=1;
        options.stop_after_capture=replay.empty()&&!options.frame_limit;
        auto result=s.at("mode")=="windowed"?play_window(s,root,trace,replay,options):simulate(s,budget,trace,replay);
#ifdef B3D_HAS_EFFECTS
        if(s.value("dock_showcase",false)) result["dock"]=effects::presentation_report(s,true);
#endif
        if(options.capture_tick&&result.at("renderer").at("capture").is_null())
            throw Error("EXECUTION_FAILED","Player ended before capture tick",{{"tick",s.at("tick")}});
        if(s.at("mode")=="headless") result["renderer"]={{"backend","none"},{"frames",0},
            {"sun_shadows",{{"requested","off"},{"active","off"},{"reason",nullptr}}}};
        if(s.contains("content")) {
            result["authored_lights"]=island_lights(s.at("content"));
            result["content_sha256"]=s.at("manifest_digest");
        }
        if(!save_slot.empty()) {
            quick_save(s);
            result["saved"]=true;
        }
        entry::report(result,s,selection,!content.empty());
        result["island"]=island_content().at("metadata");
        result["loaded"]=!load_path.empty();
        std::cout<<result.dump()<<'\n';
        return result.contains("policy")&&result.at("policy").value("failed",false)?1:0;
    } catch(const Error& e) {
        std::cout<<failure("island",e).dump()<<'\n';
    } catch(const std::exception& e) {
        std::cout<<failure("island",Error("EXECUTION_FAILED",e.what())).dump()<<'\n';
    }
    return 2;
}
