#!/usr/bin/env bash
# Offline smoke run on Ubuntu x64. See docs/game/M20_HOST.md.
set -euo pipefail
umask 077
export LC_ALL=C
suffix=''
if (( $# >= 5 )) && [[ ${@: -2:1} == --challenge ]]; then
    [[ ${!#} =~ ^[a-f0-9]{64}$ ]] || exit 2
    suffix="-${!#}"
    set -- "${@:1:$#-2}"
fi
[[ $# -ge 3 && $# -le 5 ]] || { echo 'usage: bash m20_host.sh PACKAGES TRUSTED_INDEX_SHA256 NEW_DIRECTORY [both|player|server] [--graphics] [--challenge HEX]' >&2; exit 2; }
src=$(cd -- "$1" && pwd -P)
parser=$(cd -- "$(dirname -- "$0")" && pwd -P)/m20_host_json.awk
trusted=$2
mode=${4:-both}
graphics=false
[[ $trusted =~ ^[0-9a-f]{64}$ && $mode =~ ^(player|server|both)$ && -f $parser ]] || exit 2
if (( $# == 5 )); then
    [[ $5 == --graphics && $mode != server ]] || exit 2
    graphics=true
fi
mkdir -- "$3"
cd -- "$3"
mkdir '離線 測試' evidence
root=$PWD
cd evidence
printf 'Evidence: %s\n' "$PWD"
stage=index
release=
endpoint=
worlds=null
active=false
digest() { sha256sum < "$1" | cut -d' ' -f1; }
expect() { [[ -n $1 && $1 == "$2" ]] || { echo "$stage: expected '$2', got '$1'" >&2; exit 1; }; }
get() { awk -v path="$2" -v list="${3-}" -v key="${4-}" -v wanted="${5-}" -f "$parser" "$1"; }
check() { local actual; actual=$(get "$1.json" "$2"); expect "$actual" "$3"; }
finish() {
    rc=$?
    trap - EXIT
    set +e
    if $active; then
        "$server" --root ../authority --request < stop.request > cleanup.json 2> cleanup.stderr
        rc=1
    fi
    passed=false
    [[ $rc == 0 && $stage == done ]] && passed=true
    printf '{"schema":"b3d.host.1","platform":"linux-x64","release_id":"%s","index_sha256":"%s","mode":"%s","graphics":%s,"stage":"%s","passed":%s,"clean_host_verified":false,"mission_digest":"%s","server_ticks":%s}\n' \
        "$release" "$trusted" "$mode" "$graphics" "$stage" "$passed" "$endpoint" "$worlds" > report.json || exit 1
    sha256sum -- * > ../checksums.tmp && mv ../checksums.tmp SHA256SUMS || exit 1
    cat report.json
    exit "$rc"
}
trap finish EXIT
uname -srm > os.txt
cp -- "$src/index.json" .
expect "$(digest index.json)" "$trusted"
rid=$(get index.json release_id)
[[ $rid =~ ^[0-9a-f]{64}$ ]]
release=$rid
check index external_distribution false
unpack() {
    local role=$1 name="b3d-$1-linux-x64.tar.gz" dir="$root/離線 測試/$1" exe="b3d-$1"
    stage="verify-$role"
    cp -- "$src/$name" ../
    expect "$(digest "../$name")" "$(get index.json artifact_id packages filename "$name")"
    mkdir -- "$dir"
    tar -xzf "../$name" -C "$dir" --no-same-owner
    expect "$(digest "$dir/manifest.json")" "$(get index.json manifest_digest packages filename "$name")"
    cp -- "$dir/manifest.json" "$role-manifest.json"
    awk -v files=1 -f "$parser" "$role-manifest.json" | (cd -- "$dir" && sha256sum --check --strict --status)
    expect "$(digest "$dir/$exe")" "$(get "$role-manifest.json" sha256 files path "$exe")"
    printf '%s  %s\n' "$(digest "$dir/$exe")" "$exe" >> binaries.txt
}
player="$root/離線 測試/player/b3d-player"
server="$root/離線 測試/server/b3d-server"
client=$server
if [[ $mode != server ]]; then
    unpack player
    client=$root/'離線 測試/player/b3d-client'
    expect "$(digest "$client")" "$(get player-manifest.json sha256 files path b3d-client)"
    printf '%s  b3d-client\n' "$(digest "$client")" >> binaries.txt
fi
if [[ $mode != player ]]; then unpack server; fi

run() {
    local label=$1 expected=$2 status=0
    shift 2
    stage=$label
    if [[ -n $suffix ]]; then
        printf '%q ' "${1##*/}" "${@:2}" >> commands.txt
    else
        printf '%q ' "$@" >> commands.txt
    fi
    timeout 1200 "$@" > "$label.json" 2> "$label.stderr" || status=$?
    printf '=> %s\n' "$status" >> commands.txt
    expect "$status" "$expected"
}
if [[ $mode != server ]]; then
    run capabilities 0 "$player" --capabilities
    run reference 0 "$player" --headless --trace route.jsonl --ticks 36000
    ref=$(get reference.json digest)
    [[ $ref =~ ^[0-9a-f]{64}$ ]]
    endpoint=$ref
    check reference renderer.backend none
    check reference policy.status completed
    check reference observation.landmarks.# 7
    check reference observation.beacon true
    check reference observation.returned true
    check reference observation.rewards 1
    check reference tick 5207
    run partial 1 "$player" --headless --ticks 300 --save progress.save
    check partial saved true
    check partial policy.reason tick_budget
    check partial policy.steps 300
    run restored 0 "$player" --headless --load progress.save --ticks 36000
    check restored loaded true
    check restored digest "$endpoint"
    check restored tick 5207
    check restored observation.rewards 1
    if $graphics; then
        capture="vulkan$suffix.bmp"
        run vulkan 0 "$player" --backend vulkan --capture "$capture" --replay route.jsonl --save vulkan.save
        check vulkan renderer.backend vulkan
        check vulkan renderer.fallbacks.# 0
        check vulkan replayed true
        check vulkan saved true
        check vulkan renderer.capture.hud true
        check vulkan renderer.capture.sha256 "$(digest "$capture")"
        if [[ -n $suffix ]]; then
            emitted=$(get vulkan.json renderer.capture.path)
            expect "${emitted##*/}" "$capture"
        fi
        [[ $(get vulkan.json renderer.frames) -gt 1 ]]
        check vulkan digest "$endpoint"
        run vulkan-restore 0 "$player" --headless --load vulkan.save --ticks 36000
        check vulkan-restore loaded true
        check vulkan-restore digest "$endpoint"
    fi
fi
rpc() {
    local label=$1 verb=$2 targets=$3 params=$4 exe=$5 expected=$6
    printf '{"protocol":"1.0","request_id":"host-%s","operation":"game.net.%s","targets":%s,"parameters":%s}\n' \
        "$label$suffix" "$verb" "$targets" "$params" > "$label.request"
    run "$label" "$expected" "$exe" --root ../authority --request < "$label.request"
    if [[ -n $suffix ]]; then check "$label" request_id "host-$label$suffix"; fi
    if [[ $expected == 0 ]]; then check "$label" success true; else check "$label" success false; fi
}
if [[ $mode != player ]]; then
    unset DISPLAY WAYLAND_DISPLAY PULSE_SERVER
    pair='["island","control"]'
    one='["island"]'
    printf '%s\n' '{"protocol":"1.0","request_id":"host-cleanup","operation":"game.net.stop","targets":["island","control"],"parameters":{}}' > stop.request
    active=true
    rpc start start "$pair" '{"profile":"island","seed":1}' "$server" 0
    for field in action_digest schema_digest simulation_digest tick_rate physics_profile network_version; do
        check start "result.items.0.handshake.$field" "$(get index.json "compatibility.network.$field")"
    done
    pid=$(get start.json result.server_pid)
    [[ $pid =~ ^[0-9]+$ ]]
    awk '$6 ~ /\.so/ {print $6}' "/proc/$pid/maps" | sort -u > server-modules.txt
    [[ -s server-modules.txt ]]
    if grep -Ei '/lib(X11|wayland|SDL|asound|pulse|vulkan|GL\.)' server-modules.txt; then exit 1; fi
    rpc mismatch join "$one" '{"caller":"guest","player_id":"bad","role":"player","handshake":{"simulation_digest":"wrong"}}' "$client" 5
    check mismatch error.code REVISION_CONFLICT
    check mismatch error.details.differences.simulation_digest.received wrong
    rpc join join "$one" '{"caller":"guest","player_id":"guest","role":"player"}' "$client" 0
    check join result.items.0.ready true
    rpc step step "$one" '{"ticks":12}' "$server" 0
    rpc inspect inspect "$pair" '{}' "$server" 0
    check inspect result.items.0.instance_id island
    check inspect result.items.0.tick 12
    check inspect result.items.0.active_players 1
    check inspect result.items.1.instance_id control
    check inspect result.items.1.tick 0
    check inspect result.items.1.active_players 0
    worlds='[12,0]'
    rpc stop stop "$pair" '{}' "$server" 0
    check stop result.shutdown true
    active=false
fi
stage=done
