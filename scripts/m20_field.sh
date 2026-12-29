#!/usr/bin/env bash
# Offline field evidence. Run inside a private, non-identifying directory on the test volume.
set -euo pipefail
umask 077
export LC_ALL=C PATH=/usr/bin:/bin:/usr/sbin:/sbin
die() { echo "$*" >&2; exit 2; }
[[ $# == 6 || $# == 7 ]] || die 'usage: bash m20_field.sh PACKAGES TRUSTED_INDEX_SHA256 NEW_DIRECTORY player|server CHALLENGE ALIAS [--shared-host]'
src=$(cd -- "$1" && pwd -P)
pin=$2; dst=$3; mode=$4; challenge=$5; alias=$6
[[ $mode == player || $mode == server ]] || die 'invalid mode'
[[ $pin =~ ^[a-f0-9]{64}$ && $challenge =~ ^[a-f0-9]{64}$ && $alias =~ ^[a-z][a-z0-9-]{0,31}$ ]] || die 'invalid index digest, challenge or alias'
share=()
if (( $# == 7 )); then
    [[ $7 == --shared-host ]] || die 'unknown option'
    share+=(--shared-host)
fi
tools=$(cd -- "$(dirname -- "$0")" && pwd -P)
probe=$tools/m20_machine.sh
runner=$tools/m20_host.sh
parser=$tools/m20_host_json.awk
digest() { sha256sum < "$1" | cut -d' ' -f1; }
read_key() { awk -v path="$2" -f "$parser" < "$1"; }
timestamp() { date -u +%FT%TZ; }
index=$src/index.json
[[ $(digest "$index") == "$pin" ]] || die 'index digest mismatch'
started=$(timestamp)
mkdir -- "$dst"
root=$(cd -- "$dst" && pwd -P)
case "$root/" in /home/*|/root/*|/mnt/*/Users/*) die 'Use a private directory outside user profiles. Capture paths appear in raw reports.' ;; esac
graphics=false
args=()
if [[ $mode == player ]]; then graphics=true; args+=(--graphics); fi
first=$(bash "$probe" "$root/before.json" "$index" "$pin" "${share[@]}")
status=0
bash "$runner" "$src" "$pin" "$root/host" "$mode" "${args[@]}" --challenge "$challenge" >/dev/null || status=$?
last=$(bash "$probe" "$root/after.json" "$index" "$pin" "${share[@]}")
if ((status != 0)); then die 'host run failed'; fi
[[ $(digest "$root/before.json") == "$first" && $(digest "$root/after.json") == "$last" ]] || die 'measurement changed'
report=$root/host/evidence/report.json
rid=$(read_key "$report" release_id)
[[ $rid =~ ^[a-f0-9]{64}$ && $(read_key "$report" passed) == true && $(read_key "$report" mode) == "$mode" &&
   $(read_key "$report" graphics) == "$graphics" && $(read_key "$report" platform) == linux-x64 &&
   $(read_key "$report" index_sha256) == "$pin" && $(read_key "$index" release_id) == "$rid" &&
   $(digest "$index") == "$pin" ]] || die 'host evidence mismatch'
checksums=$(digest "$root/host/evidence/SHA256SUMS")
set -C
printf '{"schema":"b3d.field.1","platform":"linux-x64","challenge":"%s","alias":"%s","release_id":"%s","index_sha256":"%s","mode":"%s","graphics":%s,"started_at":"%s","finished_at":"%s","before_sha256":"%s","after_sha256":"%s","host_checksums_sha256":"%s"}\n' \
    "$challenge" "$alias" "$rid" "$pin" "$mode" "$graphics" "$started" "$(timestamp)" "$first" "$last" "$checksums" > "$root/run.json"
digest "$root/run.json"
