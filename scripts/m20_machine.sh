#!/usr/bin/env bash
# Offline, non-elevated Ubuntu x64 inventory. No host IDs, paths, accounts or addresses.
set -euo pipefail
export LC_ALL=C PATH=/usr/bin:/bin:/usr/sbin:/sbin
umask 077
die() { printf '%s\n' "$*" >&2; exit 2; }
usage='usage: bash m20_machine.sh NEW_FILE [INDEX TRUSTED_INDEX_SHA256] [--shared-host]'
[[ $# -ge 1 && $(uname -m) == x86_64 ]] || die "$usage"
dst=$1; shift
[[ ! -e $dst && ! -L $dst ]] || die "output exists"
dir=$(dirname -- "$dst")
[[ -d $dir ]] || die "output directory missing"
# printf emits JSON punctuation. Only restricted printable ASCII fields are copied.
string() {
    if [[ -n $1 ]]; then
        printf '"%s"' "$(printf %s "$1" | tr -cd 'A-Za-z0-9_()+.:~ /,@=-')"
    else
        printf null
    fi
}
checksum() { sha256sum < "$1" | cut -d' ' -f1; }
shared=null
if [[ ${!#} == --shared-host ]]; then shared=true; set -- "${@:1:$#-1}"; fi
index_hash=null; release=null
if (( $# == 2 )); then
    [[ -f $1 && $2 =~ ^[a-fA-F0-9]{64}$ ]] || die "expected index and digest"
    hash=$(checksum "$1")
    [[ $hash == "${2,,}" ]] || die "index digest mismatch"
    parser=$(dirname -- "$0")/m20_host_json.awk
    rid=$(awk -v path=release_id -f "$parser" < "$1")
    [[ $rid =~ ^[a-f0-9]{64}$ && $(checksum "$1") == "$hash" ]] || die "invalid index"
    index_hash=$(string "$hash"); release=$(string "$rid")
elif (( $# != 0 )); then die "$usage"; fi
kernel=$(uname -r)
environment=unknown
case ${kernel,,} in *microsoft*|*wsl*) environment=wsl; shared=true ;; esac
os_value() { sed -n "s/^$1=//p" /etc/os-release | tr -d '"'; }
model=$(awk -F': ' '/^model name/{print $2;exit}' /proc/cpuinfo)
processors=$(getconf _NPROCESSORS_ONLN)
instructions=$(awk -F: '/^flags/ {n=split($2,a," "); for(i=1;i<=n;i++) if (a[i]~/^[a-zA-Z0-9_]+$/) {
    printf "%s\"%s\"", sep,a[i]; sep=","} exit}' /proc/cpuinfo)
memory=$(awk '/^MemTotal:/ {printf "%.0f",$2*1024}' /proc/meminfo)
read -r fs size free < <(df -B1 --output=fstype,size,avail -- "$dir" | tail -1)
[[ $size =~ ^[0-9]+$ && $free =~ ^[0-9]+$ && $memory =~ ^[0-9]+$ ]] || die "missing capacity"

# List resolved system libraries, not arbitrary files from the working directory.
cache=$(ldconfig -p)
libraries=''; loader=false
for soname in libc.so.6 libm.so.6 libgcc_s.so.1 libstdc++.so.6 libSDL2-2.0.so.0 libssl.so.3 libcrypto.so.3 libvulkan.so.1 libX11.so.6 libasound.so.2; do
    path=$(awk -v lib="$soname" '$1==lib && /x86-64/{print $NF;exit}' <<< "$cache")
    entry=null
    if [[ -f $path && -r $path ]]; then
        path=$(readlink -f -- "$path")
        pkg=$(dpkg-query -S "$path" 2>/dev/null | sed -n '1s/: .*//p' || :)
        version=''
        if [[ -n $pkg ]]; then version=$(dpkg-query -W -f='${Version}' "$pkg" 2>/dev/null || :); fi
        digest=$(checksum "$path")
        entry=$(printf '{"sha256":"%s","version":%s}' "$digest" "$(string "$version")")
        if [[ $soname == libvulkan.so.1 ]]; then loader=true; fi
    fi
    libraries+="${libraries:+,}\"$soname\":$entry"
done
version() {
    local v=''
    if command -v "$1" >/dev/null; then
        v=$("$1" --version 2>/dev/null | awk 'NR==1 && match($0,/[0-9]+([.][0-9]+)+/){print substr($0,RSTART,RLENGTH)}' || :)
    fi
    string "$v"
}
tools=''
for name in bash sha256sum tar gzip clang++ cmake ninja; do
    tools+="${tools:+,}\"$name\":$(version "$name")"
done
adapters=''
adapter() {
    local item
    item=$(printf '{"name":%s,"driver_version":%s,"memory_bytes":%s,"source":"%s"}' "$(string "$1")" "$(string "$2")" "$3" "$4")
    adapters+="${adapters:+,}$item"
}
smi=/usr/bin/nvidia-smi
if [[ $environment == wsl && -x /usr/lib/wsl/lib/nvidia-smi ]]; then smi=/usr/lib/wsl/lib/nvidia-smi; fi
if [[ -x $smi ]]; then
    while IFS=, read -r card driver mib; do
        mib=${mib// /}
        bytes=null
        if [[ $mib =~ ^[0-9]+$ ]]; then bytes=$((mib*1048576)); fi
        if [[ -n $driver && -n $card ]]; then adapter "$card" "${driver# }" "$bytes" nvidia-smi; fi
    done < <(timeout 8 "$smi" --query-gpu=name,driver_version,memory.total --format=csv,noheader,nounits 2>/dev/null || :)
fi
for device in /sys/class/drm/card[0-9]*/device; do
    [[ -r $device/vendor && -r $device/device ]] || continue
    if [[ $(< "$device/vendor") == 0x10de && $adapters == *nvidia-smi* ]]; then continue; fi
    driver=$(basename -- "$(readlink "$device/driver" || :)")
    ver=''
    if [[ -r $device/driver/module/version ]]; then ver=$(< "$device/driver/module/version"); fi
    if [[ -z $ver && -n $driver ]]; then ver="$driver kernel $kernel"; fi
    adapter "PCI $(< "$device/vendor"):$(< "$device/device")" "$ver" null drm
done
render=false
for node in /dev/dri/renderD* /dev/dxg; do
    if [[ -c $node && -r $node && -w $node ]]; then render=true; fi
done
tmp=$(mktemp -- "$dir/.machine-XXXXXXXX")
trap 'rm -f -- "$tmp"' EXIT
cat > "$tmp" <<EOF
{
  "schema":"b3d.machine.1","platform":"linux-x64",
  "release_id":$release,"index_sha256":$index_hash,
  "measured_at":"$(date -u +%FT%TZ)","environment":"$environment","shared_host":$shared,"clean_host_verified":false,
  "os":{"name":$(string "$(os_value NAME)"),"version":$(string "$(os_value VERSION_ID)"),"kernel":$(string "$kernel"),"arch":"x86_64"},
  "cpu":{"model":$(string "$model"),"logical_processors":$processors,"instructions":[$instructions]},
  "memory":{"total_bytes":$memory},
  "storage":{"filesystem":$(string "$fs"),"total_bytes":$size,"available_bytes":$free},
  "gpu":{"adapters":[$adapters],"render_node_access":$render,"vulkan_loader":$loader,"d3d12_loader":false,"hardware_backend_verified":false},
  "libraries":{$libraries},
  "tools":{$tools},
  "limitations":["inventory_only","physical_host_unverified","clean_host_unverified","graphics_backend_unverified","system_library_sample"]
}
EOF
# Link without replacing an existing file or following an existing directory.
ln -T -- "$tmp" "$dst"
checksum "$dst"
