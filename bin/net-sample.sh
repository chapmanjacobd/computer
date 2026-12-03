#!/usr/bin/env bash
# net-sample.sh - sample latency/loss and interface counters over time.
#
# Produces a directory that net-report.py can analyze:
#   samples.csv   cumulative counters once per interval
#   pings/*.log   ping -D output per target (per-packet timestamps)
#   targets.tsv   name<TAB>host
#   meta.txt      parameters and host identity
set -Eeuo pipefail

PROG=$(basename "$0")

usage() {
    cat <<'EOF'
Usage: net-sample.sh [options]

Sample latency, loss and interface counters over a fixed duration.

Options:
  --iface IFACE     Interface to sample (default: default-route device)
  --duration SEC    Total duration (default: 300)
  --interval SEC    Sampling interval (default: 1; ping may need >= 0.2)
  --targets LIST    Comma-separated name=host entries, or bare hosts.
                    "auto" as a host means the default gateway.
                    (default: gateway=<gw>,wan=1.1.1.1)
  --out DIR         Output directory
                    (default: $NETDIAG_HOME/samples/<host>-<utc>)
  -h, --help        Show this help

Environment:
  NETDIAG_HOME      Base directory for outputs
                    (default: ~/.local/state/netdiag)

Examples:
  net-sample.sh --duration 600 --interval 1
  net-sample.sh --duration 300 --targets gateway=auto,wan=1.1.1.1,peer=100.64.0.7
EOF
}

die() { printf '%s: %s\n' "$PROG" "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

default_dev() {
    if have jq && ip -j route show default >/dev/null 2>&1; then
        ip -j route show default | jq -r '.[0].dev // empty'
    else
        ip route show default 2>/dev/null |
            awk '{for (i=1; i<=NF; i++) if ($i=="dev") {print $(i+1); exit}}'
    fi
}

default_gw() {
    ip route show default 2>/dev/null |
        awk '{for (i=1; i<=NF; i++) if ($i=="via") {print $(i+1); exit}}'
}

is_number() { [[ ${1:-} =~ ^-?[0-9]+([.][0-9]+)?$ ]]; }

IFACE=""
DURATION=300
INTERVAL=1
TARGETS=""
OUT=""

while (($#)); do
    case $1 in
        --iface) IFACE=${2:?--iface needs a value}; shift 2 ;;
        --duration) DURATION=${2:?--duration needs a value}; shift 2 ;;
        --interval) INTERVAL=${2:?--interval needs a value}; shift 2 ;;
        --targets) TARGETS=${2:?--targets needs a value}; shift 2 ;;
        --out) OUT=${2:?--out needs a value}; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; die "unknown option: $1" ;;
    esac
done

is_number "$DURATION" || die "duration must be a number"
is_number "$INTERVAL" || die "interval must be a number"
have ping || die "ping is required"
have ethtool || die "ethtool is required"

[[ -n $IFACE ]] || IFACE=$(default_dev)
[[ -n $IFACE ]] || die "could not determine a default-route interface; use --iface"
[[ -d /sys/class/net/$IFACE ]] || die "no such interface: $IFACE"

BASE=${NETDIAG_HOME:-$HOME/.local/state/netdiag}
[[ -n $OUT ]] || OUT="$BASE/samples/$(hostname -s 2>/dev/null || hostname)-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$OUT/pings"

GW=$(default_gw)
declare -a NAMES=() HOSTS=()
add_target() {
    NAMES+=("$1")
    HOSTS+=("$2")
}

if [[ -z $TARGETS ]]; then
    add_target gateway "$GW"
    add_target wan "1.1.1.1"
else
    IFS=',' read -r -a specs <<<"$TARGETS"
    for spec in "${specs[@]}"; do
        [[ -n $spec ]] || continue
        if [[ $spec == *=* ]]; then
            n=${spec%%=*}
            h=${spec#*=}
        else
            n=$spec
            h=$spec
        fi
        [[ $h == auto ]] && h=$GW
        [[ -n $h ]] || die "target '$n' has no host"
        add_target "$n" "$h"
    done
fi
((${#NAMES[@]})) || die "no targets"

if ! ping -n -i "$INTERVAL" -c 1 -W 1 127.0.0.1 >/dev/null 2>&1; then
    printf '%s: interval %s not permitted; falling back to 1s\n' "$PROG" "$INTERVAL" >&2
    INTERVAL=1
fi

PING_D=0
if ping -D -n -c 1 -W 1 127.0.0.1 >/dev/null 2>&1; then
    PING_D=1
fi

COUNT=$(awk -v d="$DURATION" -v i="$INTERVAL" 'BEGIN {printf "%d", (d/i) + 0.999}')

safe_name() { printf '%s' "$1" | tr -c 'A-Za-z0-9_.-' '_'; }

softnet_totals() {
    local d=0 t=0 processed dropped tsq rest
    while read -r processed dropped tsq rest; do
        [[ -n ${dropped:-} && -n ${tsq:-} ]] || continue
        d=$((d + 16#$dropped))
        t=$((t + 16#$tsq))
    done </proc/net/softnet_stat
    printf '%s %s\n' "$d" "$t"
}

sample_counters() {
    local ts=$1
    local operstate speed carrier
    local rx_bytes tx_bytes rx_packets tx_packets rx_errors tx_errors
    local rx_dropped tx_dropped rx_missed
    local soft_drop soft_tsq
    local tcp_retrans tcp_lost tcp_timeouts tcp_out

    operstate=$(cat "/sys/class/net/$IFACE/operstate" 2>/dev/null || true)
    speed=$(cat "/sys/class/net/$IFACE/speed" 2>/dev/null || true)
    carrier=$(cat "/sys/class/net/$IFACE/carrier_changes" 2>/dev/null || true)
    is_number "$speed" || speed=-1
    is_number "$carrier" || carrier=0

    rx_bytes=$(cat "/sys/class/net/$IFACE/statistics/rx_bytes" 2>/dev/null || echo 0)
    tx_bytes=$(cat "/sys/class/net/$IFACE/statistics/tx_bytes" 2>/dev/null || echo 0)
    rx_packets=$(cat "/sys/class/net/$IFACE/statistics/rx_packets" 2>/dev/null || echo 0)
    tx_packets=$(cat "/sys/class/net/$IFACE/statistics/tx_packets" 2>/dev/null || echo 0)
    rx_errors=$(cat "/sys/class/net/$IFACE/statistics/rx_errors" 2>/dev/null || echo 0)
    tx_errors=$(cat "/sys/class/net/$IFACE/statistics/tx_errors" 2>/dev/null || echo 0)
    rx_dropped=$(cat "/sys/class/net/$IFACE/statistics/rx_dropped" 2>/dev/null || echo 0)
    tx_dropped=$(cat "/sys/class/net/$IFACE/statistics/tx_dropped" 2>/dev/null || echo 0)
    rx_missed=$(ethtool -S "$IFACE" 2>/dev/null | awk '$1 == "rx_missed:" {print $2; exit}')
    [[ -n $rx_missed ]] || rx_missed=0

    read -r soft_drop soft_tsq < <(softnet_totals)
    read -r tcp_retrans tcp_lost tcp_timeouts tcp_out < <(
        nstat -az 2>/dev/null | awk '
            $1 == "TcpRetransSegs"           {r=$2}
            $1 == "TcpExtTCPLostRetransmit"  {l=$2}
            $1 == "TcpExtTCPTimeouts"        {t=$2}
            $1 == "TcpOutSegs"               {o=$2}
            END {print r+0, l+0, t+0, o+0}
        '
    )

    printf '%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n' \
        "$ts" "$IFACE" "$operstate" "$carrier" "$speed" \
        "$rx_bytes" "$tx_bytes" "$rx_packets" "$tx_packets" \
        "$rx_errors" "$tx_errors" "$rx_dropped" "$tx_dropped" \
        "$rx_missed" "$soft_drop" "$soft_tsq" \
        "$tcp_retrans" "$tcp_lost" "$tcp_timeouts" "$tcp_out"
}

host_name=$(hostname 2>/dev/null || uname -n)
fqdn=$(hostname -f 2>/dev/null || true)
if [[ -n $fqdn && $fqdn != localhost && $fqdn != localhost.localdomain ]]; then
    host_name=$fqdn
fi

{
    printf 'host=%s\n' "$host_name"
    printf 'iface=%s\n' "$IFACE"
    printf 'duration=%s\n' "$DURATION"
    printf 'interval=%s\n' "$INTERVAL"
    printf 'started=%s\n' "$(date -u +%FT%TZ)"
    printf 'ping_d=%s\n' "$PING_D"
    printf 'targets=%s\n' "$TARGETS"
} >"$OUT/meta.txt"

{
    for i in "${!NAMES[@]}"; do
        printf '%s\t%s\n' "${NAMES[$i]}" "${HOSTS[$i]}"
    done
} >"$OUT/targets.tsv"

declare -a PIDS=()
cleanup() {
    local pid
    for pid in "${PIDS[@]:-}"; do
        [[ -n $pid ]] || continue
        kill "$pid" 2>/dev/null || true
    done
}
trap cleanup EXIT INT TERM

for i in "${!NAMES[@]}"; do
    name=${NAMES[$i]}
    host=${HOSTS[$i]}
    file="$OUT/pings/$(safe_name "$name").log"
    ping_args=(-n -i "$INTERVAL" -c "$COUNT" -W 2)
    ((PING_D)) && ping_args=(-D "${ping_args[@]}")
    ping "${ping_args[@]}" "$host" >"$file" 2>&1 &
    PIDS+=("$!")
done

HEADER='ts,iface,operstate,carrier_changes,speed_mbps,rx_bytes,tx_bytes,rx_packets,tx_packets,rx_errors,tx_errors,rx_dropped,tx_dropped,rx_missed,softnet_dropped,softnet_time_squeeze,tcp_retrans,tcp_lost_retrans,tcp_timeouts,tcp_out_segs'
printf '%s\n' "$HEADER" >"$OUT/samples.csv"

for ((i = 0; i <= COUNT; i++)); do
    sample_counters "$(date +%s.%N)" >>"$OUT/samples.csv"
    ((i < COUNT)) && sleep "$INTERVAL"
done

for pid in "${PIDS[@]}"; do
    wait "$pid" 2>/dev/null || true
done
PIDS=()

read -r rx_mib rx_drop rx_miss soft_drop tsq retrans out_segs < <(
    awk -F, '
        NR == 2 {rx0=$6; dr0=$12; mi0=$14; sd0=$15; ts0=$16; rt0=$17; os0=$20}
        END {
            rxd=$6-rx0;  if (rxd < 0) rxd=0
            dr=$12-dr0;  if (dr < 0) dr=0
            mi=$14-mi0;  if (mi < 0) mi=0
            sd=$15-sd0;  if (sd < 0) sd=0
            ts=$16-ts0;  if (ts < 0) ts=0
            rt=$17-rt0;  if (rt < 0) rt=0
            os=$20-os0;  if (os < 0) os=0
            printf "%.1f %d %d %d %d %d %d\n", rxd/1048576, dr, mi, sd, ts, rt, os
        }
    ' "$OUT/samples.csv"
)

{
    printf 'rx_MiB=%s\n' "$rx_mib"
    printf 'rx_dropped=%s\n' "$rx_drop"
    printf 'rx_missed=%s\n' "$rx_miss"
    printf 'softnet_dropped=%s\n' "$soft_drop"
    printf 'time_squeeze=%s\n' "$tsq"
    printf 'tcp_retrans=%s\n' "$retrans"
    printf 'tcp_out_segs=%s\n' "$out_segs"
    printf 'samples=%s\n' "$((COUNT + 1))"
} >>"$OUT/meta.txt"

printf 'sample: %s\n' "$OUT"
printf 'window: %ss, %d samples, %s MiB rx\n' "$DURATION" "$((COUNT + 1))" "$rx_mib"
printf 'counters: rx_dropped=%s rx_missed=%s softnet_dropped=%s time_squeeze=%s tcp_retrans=%s/%s\n' \
    "$rx_drop" "$rx_miss" "$soft_drop" "$tsq" "$retrans" "$out_segs"
printf 'next: net-report.py sample %q\n' "$OUT"
