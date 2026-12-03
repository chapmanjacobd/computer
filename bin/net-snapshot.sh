#!/usr/bin/env bash
# net-snapshot.sh - collect a read-only network snapshot for later analysis.
#
# The snapshot is intentionally facts-only: link/driver state, counters,
# routes, DNS, NAPI/softnet, qdiscs, logs. It does not guess at causes.
set -Eeuo pipefail

PROG=$(basename "$0")

usage() {
    cat <<'EOF'
Usage: net-snapshot.sh [options]

Collect a read-only snapshot of network state into a directory.

Options:
  --iface IFACE   Interface to inspect (default: default-route device)
  --out DIR       Output directory
                  (default: $NETDIAG_HOME/snapshots/<host>-<utc>)
  --sudo          Try sudo for privileged commands (default)
  --no-sudo       Never use sudo; run unprivileged
  -h, --help      Show this help

Sudo is tried automatically for privileged sections. If it is unavailable or
declined, the snapshot still runs without those sections.

Environment:
  NETDIAG_HOME    Base directory for outputs
                  (default: ~/.local/state/netdiag)

Output:
  metrics.json, metrics.env, summary.txt, meta.txt and raw command output.
  metrics.env is bash-sourceable; metrics.json is for net-report.py.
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

json_escape() {
    printf '%s' "${1:-}" |
        sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e 's/\t/ /g' -e 's/\r/ /g'
}

is_number() { [[ ${1:-} =~ ^-?[0-9]+([.][0-9]+)?$ ]]; }

IFACE=""
OUT=""
WANT_SUDO=1

while (($#)); do
    case $1 in
        --iface) IFACE=${2:?--iface needs a value}; shift 2 ;;
        --out) OUT=${2:?--out needs a value}; shift 2 ;;
        --sudo) WANT_SUDO=1; shift ;;
        --no-sudo) WANT_SUDO=0; shift ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; die "unknown option: $1" ;;
    esac
done

[[ -n $IFACE ]] || IFACE=$(default_dev)
[[ -n $IFACE ]] || die "could not determine a default-route interface; use --iface"
[[ -d /sys/class/net/$IFACE ]] || die "no such interface: $IFACE"

BASE=${NETDIAG_HOME:-$HOME/.local/state/netdiag}
[[ -n $OUT ]] || OUT="$BASE/snapshots/$(hostname -s 2>/dev/null || hostname)-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$OUT"

SUDO=()
if ((WANT_SUDO)) && [[ ${EUID:-$(id -u)} -ne 0 ]] && have sudo; then
    if sudo -n true 2>/dev/null; then
        SUDO=(sudo -n)
    elif [[ -t 0 ]] && sudo -v; then
        # Prompt once, then use the cached credentials non-interactively.
        SUDO=(sudo -n)
    else
        printf '%s: sudo unavailable; privileged sections will be skipped\n' "$PROG" >&2
    fi
fi

run() {
    local file=$1
    shift
    { "${SUDO[@]}" "$@"; } >"$file" 2>&1 || true
}

sysval() {
    local f="/sys/class/net/$IFACE/statistics/$1"
    if [[ -r $f ]]; then cat "$f"; else printf '0'; fi
}

eth_stat() {
    have ethtool || return 0
    ethtool -S "$IFACE" 2>/dev/null | awk -v k="$1" '$1 == k":" {print $2; exit}' || true
}

softnet_totals() {
    local d=0 t=0 processed dropped tsq rest
    while read -r processed dropped tsq rest; do
        [[ -n ${dropped:-} && -n ${tsq:-} ]] || continue
        d=$((d + 16#$dropped))
        t=$((t + 16#$tsq))
    done </proc/net/softnet_stat
    printf '%s %s\n' "$d" "$t"
}

nstat_val() {
    have nstat || return 0
    nstat -az 2>/dev/null | awk -v k="$1" '$1 == k {print $2; exit}' || true
}

ethtool_current() {
    local mode=$1 key=$2
    have ethtool || return 0
    ethtool "$mode" "$IFACE" 2>/dev/null |
        awk -v key="$key" '
            /Current hardware settings/ {cur=1; next}
            cur && $1 == key":" {print $2; exit}
        ' || true
}

pci_addr=$(basename "$(readlink -f "/sys/class/net/$IFACE/device" 2>/dev/null || true)" 2>/dev/null || true)

irq_affinity() {
    local irq irqs aff=""
    irqs=$(awk -v i="$IFACE" '$0 ~ i {sub(":", "", $1); print $1}' /proc/interrupts 2>/dev/null || true)
    for irq in $irqs; do
        [[ -r /proc/irq/$irq/smp_affinity_list ]] || continue
        aff+="${irq}:$(cat /proc/irq/$irq/smp_affinity_list) "
    done
    printf '%s' "${aff% }"
}

aspm_state() {
    [[ -n $pci_addr ]] && have lspci || return 0
    "${SUDO[@]}" lspci -vv -s "$pci_addr" 2>/dev/null |
        awk '/LnkCtl:/ {if (match($0, /ASPM [^;]+/)) {print substr($0, RSTART, RLENGTH); exit}}' || true
}

host_name=$(hostname 2>/dev/null || uname -n)
fqdn=$(hostname -f 2>/dev/null || true)
if [[ -n $fqdn && $fqdn != localhost && $fqdn != localhost.localdomain ]]; then
    host_name=$fqdn
fi
kernel=$(uname -srm)
distro=$( (source /etc/os-release 2>/dev/null && printf '%s' "${PRETTY_NAME:-}") || true)
virt=$(systemd-detect-virt 2>/dev/null || true)
cpu_model=$(awk -F: '/model name/ {sub(/^ +/, "", $2); print $2; exit}' /proc/cpuinfo 2>/dev/null || true)
gw_ip=$(default_gw)
ts_ip=$(tailscale ip -4 2>/dev/null | head -n1 || true)
driver=$(ethtool -i "$IFACE" 2>/dev/null | awk '/^driver:/ {print $2; exit}' || true)
driver_ver=$(ethtool -i "$IFACE" 2>/dev/null | awk '/^version:/ {print $2; exit}' || true)
firmware=$(ethtool -i "$IFACE" 2>/dev/null | awk '/^firmware-version:/ {print $2; exit}' || true)
eee=$(ethtool --show-eee "$IFACE" 2>/dev/null | awk -F': ' '/EEE status/ {print $2; exit}' || true)
aspm=$(aspm_state)
governor=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || true)
affinity=$(irq_affinity)

operstate=$(cat "/sys/class/net/$IFACE/operstate" 2>/dev/null || true)
speed=$(cat "/sys/class/net/$IFACE/speed" 2>/dev/null || true)
duplex=$(cat "/sys/class/net/$IFACE/duplex" 2>/dev/null || true)
mtu=$(cat "/sys/class/net/$IFACE/mtu" 2>/dev/null || true)
carrier_changes=$(cat "/sys/class/net/$IFACE/carrier_changes" 2>/dev/null || true)

rx_bytes=$(sysval rx_bytes)
tx_bytes=$(sysval tx_bytes)
rx_packets=$(sysval rx_packets)
tx_packets=$(sysval tx_packets)
rx_errors=$(sysval rx_errors)
tx_errors=$(sysval tx_errors)
rx_dropped=$(sysval rx_dropped)
tx_dropped=$(sysval tx_dropped)
rx_missed=$(eth_stat rx_missed); rx_missed=${rx_missed:-0}
read -r softnet_dropped softnet_tsq < <(softnet_totals)

tcp_retrans=$(nstat_val TcpRetransSegs); tcp_retrans=${tcp_retrans:-0}
tcp_out_segs=$(nstat_val TcpOutSegs); tcp_out_segs=${tcp_out_segs:-0}
tcp_lost_retrans=$(nstat_val TcpExtTCPLostRetransmit); tcp_lost_retrans=${tcp_lost_retrans:-0}
tcp_timeouts=$(nstat_val TcpExtTCPTimeouts); tcp_timeouts=${tcp_timeouts:-0}

ring_rx=$(ethtool_current -g RX); [[ -n $ring_rx ]] || ring_rx=-1
ring_tx=$(ethtool_current -g TX); [[ -n $ring_tx ]] || ring_tx=-1
channels_combined=$(ethtool_current -l Combined)
channels_rx=$(ethtool_current -l RX); [[ -n $channels_rx ]] || channels_rx=${channels_combined:--1}
channels_tx=$(ethtool_current -l TX); [[ -n $channels_tx ]] || channels_tx=${channels_combined:--1}

get_sysctl() { sysctl -n "$1" 2>/dev/null || true; }
sys_backlog=$(get_sysctl net.core.netdev_max_backlog)
sys_budget=$(get_sysctl net.core.netdev_budget)
sys_budget_usecs=$(get_sysctl net.core.netdev_budget_usecs)
sys_dev_weight=$(get_sysctl net.core.dev_weight)
sys_cc=$(get_sysctl net.ipv4.tcp_congestion_control)
sys_qdisc=$(get_sysctl net.core.default_qdisc)
sys_rmem_max=$(get_sysctl net.core.rmem_max)
sys_wmem_max=$(get_sysctl net.core.wmem_max)

declare -a JSON=()
declare -A ENV=()

add_str() {
    local k=$1 v=${2:-}
    ENV[$k]=$v
    JSON+=("$(printf '"%s": "%s"' "$k" "$(json_escape "$v")")")
}

add_num() {
    local k=$1 v=${2:-0}
    is_number "$v" || v=0
    ENV[$k]=$v
    JSON+=("$(printf '"%s": %s' "$k" "$v")")
}

add_str host "$host_name"
add_str timestamp "$(date -u +%FT%TZ)"
add_str kernel "$kernel"
add_str distro "$distro"
add_str virt "$virt"
add_str cpu "$cpu_model"
add_str iface "$IFACE"
add_str operstate "$operstate"
add_str driver "$driver"
add_str driver_version "$driver_ver"
add_str firmware "$firmware"
add_str duplex "$duplex"
add_str eee "$eee"
add_str aspm "$aspm"
add_str cpu_governor "$governor"
add_str irq_affinity "$affinity"
add_str default_gateway "$gw_ip"
add_str tailscale_ipv4 "$ts_ip"
add_num speed_mbps "$speed"
add_num mtu "$mtu"
add_num carrier_changes "$carrier_changes"
add_num ring_rx "$ring_rx"
add_num ring_tx "$ring_tx"
add_num channels_rx "$channels_rx"
add_num channels_tx "$channels_tx"
add_num rx_bytes "$rx_bytes"
add_num tx_bytes "$tx_bytes"
add_num rx_packets "$rx_packets"
add_num tx_packets "$tx_packets"
add_num rx_errors "$rx_errors"
add_num tx_errors "$tx_errors"
add_num rx_dropped "$rx_dropped"
add_num tx_dropped "$tx_dropped"
add_num rx_missed "$rx_missed"
add_num softnet_dropped "$softnet_dropped"
add_num softnet_time_squeeze "$softnet_tsq"
add_num tcp_retrans_segs "$tcp_retrans"
add_num tcp_out_segs "$tcp_out_segs"
add_num tcp_lost_retrans "$tcp_lost_retrans"
add_num tcp_timeouts "$tcp_timeouts"
add_num net_core_netdev_max_backlog "$sys_backlog"
add_num net_core_netdev_budget "$sys_budget"
add_num net_core_netdev_budget_usecs "$sys_budget_usecs"
add_num net_core_dev_weight "$sys_dev_weight"
add_num net_core_rmem_max "$sys_rmem_max"
add_num net_core_wmem_max "$sys_wmem_max"
add_str net_ipv4_tcp_congestion_control "$sys_cc"
add_str net_core_default_qdisc "$sys_qdisc"

{
    printf '{\n'
    for i in "${!JSON[@]}"; do
        ((i > 0)) && printf ',\n'
        printf '  %s' "${JSON[$i]}"
    done
    printf '\n}\n'
} >"$OUT/metrics.json"

{
    for k in "${!ENV[@]}"; do
        printf '%s=%q\n' "$k" "${ENV[$k]}"
    done
} >"$OUT/metrics.env"

{
    printf 'host=%s\n' "$host_name"
    printf 'timestamp=%s\n' "$(date -u +%FT%TZ)"
    printf 'iface=%s\n' "$IFACE"
    printf 'kernel=%s\n' "$kernel"
    printf 'distro=%s\n' "$distro"
    printf 'virt=%s\n' "$virt"
    printf 'cpu=%s\n' "$cpu_model"
    printf 'default_gateway=%s\n' "$gw_ip"
} >"$OUT/meta.txt"

run "$OUT/ip-addr.txt" ip -d addr show
run "$OUT/ip-route.txt" ip route show
run "$OUT/ip-route6.txt" ip -6 route show
run "$OUT/ip-neigh.txt" ip neigh show
run "$OUT/ip-link.txt" ip -d -s link show
run "$OUT/ethtool-info.txt" ethtool -i "$IFACE"
run "$OUT/ethtool-stats.txt" ethtool -S "$IFACE"
run "$OUT/ethtool-ring.txt" ethtool -g "$IFACE"
run "$OUT/ethtool-channels.txt" ethtool -l "$IFACE"
run "$OUT/ethtool-features.txt" ethtool -k "$IFACE"
run "$OUT/ethtool-eee.txt" ethtool --show-eee "$IFACE"
run "$OUT/softnet_stat.txt" cat /proc/net/softnet_stat
run "$OUT/nstat.txt" nstat -az
run "$OUT/ss-summary.txt" ss -s
run "$OUT/ss-listen.txt" ss -tulpn
run "$OUT/qdisc.txt" tc -s qdisc show
run "$OUT/resolv.conf.txt" cat /etc/resolv.conf
run "$OUT/resolvectl.txt" resolvectl status
run "$OUT/nmcli.txt" nmcli device status
run "$OUT/networkctl.txt" networkctl status
run "$OUT/systemctl-failed.txt" systemctl --failed --no-pager
run "$OUT/dmesg.txt" dmesg
run "$OUT/journal-kernel.txt" journalctl -k -b --no-pager -n 200
run "$OUT/iw.txt" iw dev
run "$OUT/iw-link.txt" iw dev "$IFACE" link
run "$OUT/tailscale-status.txt" tailscale status
run "$OUT/tailscale-netcheck.txt" tailscale netcheck
if [[ -n $pci_addr ]]; then
    run "$OUT/lspci.txt" lspci -vv -s "$pci_addr"
fi

cat >"$OUT/summary.txt" <<EOF
host:            $host_name
iface:           $IFACE ($operstate)
driver:          ${driver:-unknown} ${driver_ver:-}
firmware:        ${firmware:-unknown}
link:            ${speed:-?} Mb/s ${duplex:-?}, mtu $mtu
eee/aspm:        ${eee:-?} / ${aspm:-?}
ring/queues:     rx=${ring_rx/#-1/?} tx=${ring_tx/#-1/?}, rxq=${channels_rx/#-1/?} txq=${channels_tx/#-1/?}
carrier changes: ${carrier_changes:-?}
rx/tx bytes:     $rx_bytes / $tx_bytes
rx errors/drops: $rx_errors / $rx_dropped
rx missed:       $rx_missed
softnet drops:   $softnet_dropped (time_squeeze $softnet_tsq)
tcp retrans:     $tcp_retrans / $tcp_out_segs out segs
gateway:         ${gw_ip:-none}
tailscale ipv4:  ${ts_ip:-none}
irq affinity:    ${affinity:-unknown}
sysctl:          backlog=$sys_backlog budget=$sys_budget/${sys_budget_usecs}us dev_weight=$sys_dev_weight cc=$sys_cc qdisc=$sys_qdisc
EOF

printf 'snapshot: %s\n' "$OUT"
