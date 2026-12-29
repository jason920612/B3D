#include "api.hpp"
#ifdef B3D_MODULES
#ifdef B3D_HAS_ASSETS
#include "assets/module.hpp"
#endif
#ifdef B3D_HAS_PHYSICS
#include "physics/module.hpp"
#endif
#ifdef B3D_HAS_PLAY
#include "play/module.hpp"
#endif
#ifdef B3D_HAS_LIGHTING
#include "lighting/module.hpp"
#endif
#ifdef B3D_HAS_WORLD
#include "world/module.hpp"
#endif
#ifdef B3D_HAS_ANIMATION
#include "animation/module.hpp"
#endif
#ifdef B3D_HAS_NPC
#include "npc/module.hpp"
#endif
#ifdef B3D_HAS_NETWORK
#include "network/module.hpp"
#endif
#ifdef B3D_HAS_ADVANCED
#include "advanced/module.hpp"
#endif
#ifdef B3D_HAS_EFFECTS
#include "effects/module.hpp"
#endif
#ifdef B3D_HAS_EDITOR
#include "editor/module.hpp"
#endif
#ifdef B3D_HAS_TRIAL
#include "trial/module.hpp"
#endif
#ifdef B3D_HAS_RELEASE
#include "release/module.hpp"
#endif
namespace b3d {
J extension_operation(const Path& root,const J& request) {
    auto op=request.at("operation").get<std::string>();
#ifdef B3D_SERVER_ONLY
    // Only the local server CLI exposes the offline city simulation.
    if (op=="game.crowd.simulate") return npc::operation(root,request);
    if (op=="game.input.submit" || network::handles(op))
        return network::operation(root,request);
#else
#ifdef B3D_HAS_NETWORK
    if (op=="game.input.submit" && request.at("parameters").contains("connection_id"))
        return network::operation(root,request);
#endif
#ifdef B3D_HAS_ASSETS
    if (assets::handles(op)) return assets::operation(root,request);
#endif
#ifdef B3D_HAS_PHYSICS
    if (physics::handles(op)) return physics::operation(root,request);
#endif
#ifdef B3D_HAS_PLAY
    if (play::handles(op)) return play::operation(root,request);
#endif
#ifdef B3D_HAS_LIGHTING
    if (lighting::handles(op)) return lighting::operation(root,request);
#endif
#ifdef B3D_HAS_WORLD
    if (world::handles(op)) return world::operation(root,request);
#endif
#ifdef B3D_HAS_ANIMATION
    if (animation::handles(op)) return animation::operation(root,request);
#endif
#ifdef B3D_HAS_NPC
    if (npc::handles(op)) return npc::operation(root,request);
#endif
#ifdef B3D_HAS_NETWORK
    if (network::handles(op)) return network::operation(root,request);
#endif
#ifdef B3D_HAS_ADVANCED
    if (advanced::handles(op)) return advanced::operation(root,request);
#endif
#ifdef B3D_HAS_EFFECTS
    if (effects::handles(op)) return effects::operation(root,request);
#endif
#ifdef B3D_HAS_EDITOR
    if (editor::handles(op)) return editor::operation(root,request);
#endif
#ifdef B3D_HAS_TRIAL
    if (trial::handles(op)) return trial::operation(root,request);
#endif
#ifdef B3D_HAS_RELEASE
    if (release::handles(op)) return release::operation(root,request);
#endif
#endif
    throw Error("INVALID_ARGUMENT","Unknown operation",{{"operation",op}});
}
}
#endif
