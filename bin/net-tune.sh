#!/usr/bin/env bash
# net-tune.sh - evidence-based, driver-agnostic network tuning.
#
# Discovers the interface, IRQ(s) and least-busy CPU, prints a plan, and only
# changes anything with --apply. Changes are recorded in a manifest that
# net-tune.sh --rollback can restore.
set -Eeuo pipefail

PROG=$(basename "$0")
STATE_DIR=${NETDIAG_STATE:-/var/lib/netdiag}

usage() {
    cat <<'EOF'
Usage: net-tune.sh [options]

Suggest (and optionally apply) generic network tuning:
  - net.core.netdev_max_backlog / netdev_budget / netdev_budget_usecs
  - net.core.dev_weight
  - net.ipv4.tcp_congestion_control=bbr when available
  - NIC IRQ affinity to the least-busy CPU

Options:
  --iface IFACE     Interface to tune (default: default-route device)
  --cpu N           Target CPU for the NIC IRQ (default: least busy)
  --apply           Apply the plan (default is dry-run)
  --persist         Also write sysctl.d/modules-load.d and a systemd service
                    for IRQ affinity (requires --apply)
  --rollback FILE   Restore a previous manifest
  -h, --help        Show this help

--apply and --rollback re-exec with sudo automatically when possible; if sudo
is unavailable or declined, they exit with an error because root is required.

Environment:
  NETDIAG_STATE     Manifest directory (default: /var/lib/netdiag)

Examples:
  sudo net-tune.sh
  sudo net-tune.sh --apply
  sudo net-tune.sh --apply --persist
  sudo net-tune.sh --rollback /var/lib/netdiag/tune-host-20261203T170000Z.sh
EOF
}

die() { printf '%s: %s\n' "$PROG" "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

SYSCTL=$(command -v sysctl || true)
[[ -n $SYSCTL ]] || SYSCTL=/usr/sbin/sysctl
MODPROBE=$(command -v modprobe || true)
[[ -n $MODPROBE ]] || MODPROBE=/usr/sbin/modprobe

default_dev() {
    if have jq && ip -j route show default >/dev/null 2>&1; then
        ip -j route show default | jq -r '.[0].dev // empty'
    else
        ip route show default 2>/dev/null |
            awk '{for (i=1; i<=NF; i++) if ($i=="dev") {print $(i+1); exit}}'
    fi
}

require_root() {
    [[ ${EUID:-$(id -u)} -eq 0 ]] || die "run with sudo for --apply/--rollback"
}

maybe_reexec_root() {
    [[ ${EUID:-$(id -u)} -eq 0 ]] && return 0
    [[ $APPLY -eq 1 || -n $ROLLBACK ]] || return 0
    have sudo || return 0

    local self
    self=$(readlink -f -- "$0" 2>/dev/null || printf '%s' "$0")
    if sudo -n true 2>/dev/null; then
        exec sudo -n -- "$self" "${ORIG_ARGS[@]}"
    elif [[ -t 0 ]] && sudo -v; then
        # Credentials cached; re-exec with a non-interactive sudo.
        exec sudo -n -- "$self" "${ORIG_ARGS[@]}"
    fi
}

sysctl_get() { "$SYSCTL" -n "$1" 2>/dev/null || true; }

cpu_stats() {
    awk '/^cpu[0-9]+ / {
        total = 0
        for (i = 2; i <= 9; i++) total += $i
        idle = $5 + $6
        print $1, total, idle
    }' /proc/stat
}

pick_cpu() {
    local -A t0=() i0=()
    local cpu total idle best="" best_busy=101 dt di busy
    while read -r cpu total idle; do
        t0[$cpu]=$total
        i0[$cpu]=$idle
    done < <(cpu_stats)
    sleep 1
    while read -r cpu total idle; do
        dt=$((total - ${t0[$cpu]:-$total}))
        di=$((idle - ${i0[$cpu]:-$idle}))
        ((dt > 0)) || continue
        busy=$(((dt - di) * 100 / dt))
        if ((busy < best_busy)); then
            best_busy=$busy
            best=${cpu#cpu}
        fi
    done < <(cpu_stats)
    printf '%s %s\n' "$best" "$best_busy"
}

irqs_for() {
    awk -v i="$1" '$0 ~ i {sub(":", "", $1); print $1}' /proc/interrupts 2>/dev/null || true
}

IFACE=""
CPU=""
APPLY=0
PERSIST=0
ROLLBACK=""

ORIG_ARGS=("$@")

while (($#)); do
    case $1 in
        --iface) IFACE=${2:?--iface needs a value}; shift 2 ;;
        --cpu) CPU=${2:?--cpu needs a value}; shift 2 ;;
        --apply) APPLY=1; shift ;;
        --persist) PERSIST=1; shift ;;
        --rollback) ROLLBACK=${2:?--rollback needs a value}; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; die "unknown option: $1" ;;
    esac
done

maybe_reexec_root

if [[ -n $ROLLBACK ]]; then
    require_root
    [[ -r $ROLLBACK ]] || die "cannot read manifest: $ROLLBACK"
    # shellcheck disable=SC1090
    source "$ROLLBACK"
    declare -p OLD_SYS >/dev/null 2>&1 || die "manifest has no OLD_SYS array"

    for pair in "${OLD_SYS[@]}"; do
        "$SYSCTL" -w "$pair" >/dev/null
    done
    for pair in "${OLD_IRQ[@]:-}"; do
        [[ -n $pair ]] || continue
        irq=${pair%%=*}
        aff=${pair#*=}
        if [[ -d /proc/irq/$irq ]]; then
            printf '%s\n' "$aff" >"/proc/irq/$irq/smp_affinity_list"
        fi
    done

    if declare -p CREATED_FILES >/dev/null 2>&1 &&
        printf '%s\n' "${CREATED_FILES[@]}" | grep -q 'netdiag-irq-affinity.service'; then
        systemctl disable --now netdiag-irq-affinity.service >/dev/null 2>&1 || true
    fi
    if declare -p CREATED_FILES >/dev/null 2>&1; then
        for path in "${CREATED_FILES[@]}"; do
            [[ -n $path ]] || continue
            rm -f "$path" || true
        done
    fi
    if declare -p EXISTING_FILES >/dev/null 2>&1; then
        for entry in "${EXISTING_FILES[@]}"; do
            [[ -n $entry ]] || continue
            path=${entry%%|*}
            backup=${entry#*|}
            if [[ -e $backup ]]; then
                cp -a "$backup" "$path" || true
            fi
        done
    fi
    systemctl daemon-reload >/dev/null 2>&1 || true
    "$SYSCTL" --system >/dev/null 2>&1 || true
    printf 'rolled back: %s\n' "$ROLLBACK"
    exit 0
fi

((PERSIST == 0)) || ((APPLY == 1)) || die "--persist requires --apply"

[[ -n $IFACE ]] || IFACE=$(default_dev)
[[ -n $IFACE ]] || die "could not determine a default-route interface; use --iface"
[[ -d /sys/class/net/$IFACE ]] || die "no such interface: $IFACE"

mapfile -t IRQS < <(irqs_for "$IFACE")

if [[ -z $CPU ]]; then
    read -r CPU CPU_BUSY < <(pick_cpu)
else
    CPU_BUSY="?"
fi
[[ -n $CPU ]] || die "could not determine a target CPU; use --cpu"
[[ $CPU =~ ^[0-9]+$ ]] || die "cpu must be an integer"
((CPU < $(nproc))) || die "cpu $CPU is out of range (0..$(($(nproc) - 1)))"

declare -a OLD_SYS=() NEW_SYS=()
declare -a OLD_IRQ=() NEW_IRQ=()

add_sys_change() {
    local key=$1 new=$2 cur
    cur=$(sysctl_get "$key")
    [[ -n $cur && $cur == "$new" ]] && return 0
    OLD_SYS+=("$key=$cur")
    NEW_SYS+=("$key=$new")
}

backlog=$(sysctl_get net.core.netdev_max_backlog)
[[ $backlog =~ ^[0-9]+$ ]] && ((backlog < 4096)) &&
    add_sys_change net.core.netdev_max_backlog 16384

budget=$(sysctl_get net.core.netdev_budget)
[[ $budget =~ ^[0-9]+$ ]] && ((budget < 600)) &&
    add_sys_change net.core.netdev_budget 1200

budget_usecs=$(sysctl_get net.core.netdev_budget_usecs)
[[ $budget_usecs =~ ^[0-9]+$ ]] && ((budget_usecs < 4000)) &&
    add_sys_change net.core.netdev_budget_usecs 8000

dev_weight=$(sysctl_get net.core.dev_weight)
[[ $dev_weight =~ ^[0-9]+$ ]] && ((dev_weight < 128)) &&
    add_sys_change net.core.dev_weight 128

cc=$(sysctl_get net.ipv4.tcp_congestion_control)
avail=$(sysctl_get net.ipv4.tcp_available_congestion_control)
if [[ $cc != "bbr" ]]; then
    if [[ $avail == *bbr* ]] || "$MODPROBE" -n tcp_bbr >/dev/null 2>&1; then
        add_sys_change net.ipv4.tcp_congestion_control bbr
    fi
fi

for irq in "${IRQS[@]:-}"; do
    [[ -n $irq ]] || continue
    cur=$(cat "/proc/irq/$irq/smp_affinity_list" 2>/dev/null || true)
    [[ -n $cur ]] || continue
    if [[ $cur == "$CPU" ]]; then
        continue
    fi
    OLD_IRQ+=("$irq=$cur")
    NEW_IRQ+=("$irq=$CPU")
done

printf 'interface:   %s\n' "$IFACE"
printf 'irqs:        %s\n' "${IRQS[*]:-none found}"
printf 'target cpu:  %s (busy %s%%)\n' "$CPU" "$CPU_BUSY"
printf 'congestion:  %s -> %s\n' "${cc:-?}" "$( [[ ${NEW_SYS[*]:-} == *tcp_congestion_control=bbr* ]] && printf bbr || printf '%s' "${cc:-?}" )"

if ((${#OLD_SYS[@]} == 0 && ${#OLD_IRQ[@]} == 0)); then
    printf '\nNo changes suggested.\n'
    exit 0
fi

printf '\nPlan:\n'
for i in "${!OLD_SYS[@]}"; do
    printf '  sysctl %s: %s -> %s\n' \
        "${OLD_SYS[$i]%%=*}" "${OLD_SYS[$i]#*=}" "${NEW_SYS[$i]#*=}"
done
for i in "${!OLD_IRQ[@]}"; do
    printf '  irq %s affinity: %s -> %s\n' \
        "${OLD_IRQ[$i]%%=*}" "${OLD_IRQ[$i]#*=}" "${NEW_IRQ[$i]#*=}"
done

if ((APPLY == 0)); then
    printf '\nDry run. Re-run with --apply to change these values.\n'
    exit 0
fi

require_root
mkdir -p "$STATE_DIR"

TS=$(date -u +%Y%m%dT%H%M%SZ)
HOST=$(hostname -s 2>/dev/null || hostname)
MANIFEST="$STATE_DIR/tune-$HOST-$TS.sh"
BACKUP_DIR="$STATE_DIR/tune-$HOST-$TS.files"
mkdir -p "$BACKUP_DIR"

declare -a PERSIST_FILES=() CREATED_FILES=() EXISTING_FILES=()
if ((PERSIST)); then
    PERSIST_FILES+=("/etc/sysctl.d/99-netdiag-tuning.conf")
    if [[ ${NEW_SYS[*]:-} == *tcp_congestion_control=bbr* ||
        $(sysctl_get net.ipv4.tcp_congestion_control) == "bbr" ]]; then
        PERSIST_FILES+=("/etc/modules-load.d/tcp_bbr.conf")
    fi
    if ((${#NEW_IRQ[@]})); then
        PERSIST_FILES+=(
            "/usr/local/sbin/netdiag-irq-affinity.sh"
            "/etc/systemd/system/netdiag-irq-affinity.service"
        )
    fi

    for path in "${PERSIST_FILES[@]}"; do
        if [[ -e $path ]]; then
            backup="$BACKUP_DIR/$(printf '%s' "$path" | tr '/' '_')"
            cp -a "$path" "$backup"
            EXISTING_FILES+=("$path|$backup")
        else
            CREATED_FILES+=("$path")
        fi
    done
fi

emit_array() {
    local name=$1
    shift
    printf 'declare -a %s=(' "$name"
    printf '%q ' "$@"
    printf ')\n'
}

{
    printf '#!/usr/bin/env bash\n'
    printf '# Generated by %s on %s\n' "$PROG" "$TS"
    printf 'IFACE=%q\n' "$IFACE"
    printf 'CPU=%q\n' "$CPU"
    emit_array OLD_SYS "${OLD_SYS[@]}"
    emit_array NEW_SYS "${NEW_SYS[@]}"
    emit_array OLD_IRQ "${OLD_IRQ[@]}"
    emit_array NEW_IRQ "${NEW_IRQ[@]}"
    emit_array CREATED_FILES "${CREATED_FILES[@]}"
    emit_array EXISTING_FILES "${EXISTING_FILES[@]}"
} >"$MANIFEST"
chmod 600 "$MANIFEST"

printf '\nApplying...\n'
if [[ ${NEW_SYS[*]:-} == *tcp_congestion_control=bbr* ]]; then
    "$MODPROBE" tcp_bbr 2>/dev/null || true
fi
for pair in "${NEW_SYS[@]:-}"; do
    [[ -n $pair ]] || continue
    "$SYSCTL" -w "$pair"
done
for pair in "${NEW_IRQ[@]:-}"; do
    [[ -n $pair ]] || continue
    irq=${pair%%=*}
    aff=${pair#*=}
    printf '%s\n' "$aff" >"/proc/irq/$irq/smp_affinity_list"
done

if ((PERSIST)); then
    {
        printf '# Generated by %s on %s\n' "$PROG" "$TS"
        printf '# Roll back with: sudo net-tune.sh --rollback %s\n' "$MANIFEST"
        for key in \
            net.core.netdev_max_backlog \
            net.core.netdev_budget \
            net.core.netdev_budget_usecs \
            net.core.dev_weight \
            net.ipv4.tcp_congestion_control; do
            val=$(sysctl_get "$key")
            [[ -n $val ]] && printf '%s = %s\n' "$key" "$val"
        done
    } >"/etc/sysctl.d/99-netdiag-tuning.conf"

    if [[ $(sysctl_get net.ipv4.tcp_congestion_control) == "bbr" ]]; then
        printf 'tcp_bbr\n' >"/etc/modules-load.d/tcp_bbr.conf"
    fi

    if ((${#NEW_IRQ[@]})); then
        cat >"/usr/local/sbin/netdiag-irq-affinity.sh" <<EOF
#!/bin/sh
IFACE=\${IFACE:-$IFACE}
CPU=\${CPU:-$CPU}
for irq in \$(awk -v i="\$IFACE" '\$0 ~ i {sub(":", "", \$1); print \$1}' /proc/interrupts); do
    [ -d "/proc/irq/\$irq" ] && printf '%s\\n' "\$CPU" >"/proc/irq/\$irq/smp_affinity_list"
done
EOF
        chmod 755 "/usr/local/sbin/netdiag-irq-affinity.sh"
        cat >"/etc/systemd/system/netdiag-irq-affinity.service" <<EOF
[Unit]
Description=Pin NIC IRQ to a dedicated CPU
After=network.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/netdiag-irq-affinity.sh
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF
        systemctl daemon-reload || true
        systemctl enable --now netdiag-irq-affinity.service || true
    fi

    "$SYSCTL" --system >/dev/null 2>&1 || true
fi

printf 'manifest: %s\n' "$MANIFEST"
printf 'rollback: sudo %s --rollback %s\n' "$PROG" "$MANIFEST"
