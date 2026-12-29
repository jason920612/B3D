#ifndef B3D_NET_CLIENT
// Read-only: never start an authority or acquire its administrative endpoint.
J checkpoint_summary(const Path& path) {
    const auto snapshot = J::parse(read_file(path));
    const auto& state = snapshot.at("state");
    const auto digest = sha256(state.dump());
    if (digest != snapshot.at("digest").get<std::string>())
        throw Error("REVISION_CONFLICT", "Checkpoint digest mismatch");
    const auto& worlds = state.at("worlds");
    if (!worlds.is_object() || worlds.empty())
        throw Error("INVALID_ARGUMENT", "Expected a nonempty world map");
    auto items = J::array();
    bool stopped = true;
    for (const auto& [id, world] : worlds.items()) {
        std::size_t queued = 0;
        for (const auto& account : world.at("accounts"))
            for (const auto& record : account.at("records"))
                if (record.at("status") == "queued") ++queued;
        const auto active = world.at("active").get<bool>();
        const auto peers = world.at("peers").size();
        const auto reservations = world.at("reserved").size();
        stopped = stopped && !active && !peers && !queued && !reservations;
        items.push_back({{"instance_id",id},{"world_id",world.at("world_id")},
                         {"tick",world.at("tick")},{"active",active},{"connections",peers},
                         {"queued_inputs",queued},{"reservations",reservations}});
    }
    return {{"protocol","1.0"},{"success",true},{"result",{
        {"state_sha256",digest},{"clean_stop",stopped},{"items",items}}}};
}
#endif

