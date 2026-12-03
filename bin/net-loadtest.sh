#!/usr/bin/env bash
# net-loadtest.sh - measure throughput and latency under load.
#
# Uses iperf3 or curl for traffic, and net-sample.sh for the latency/counter
# time series. No assumptions about the NIC driver or interface name.
set -Eeuo pipefail

PROG=$(basename "$0")
SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
NET_SAMPLE="$SCRIPT_DIR/net-sample.sh"
NET_REPORT="$SCRIPT_DIR/net-report.py"

usage() {
    cat <<'EOF'
Usage: net-loadtest.sh [options]

Measure throughput plus latency and interface counters under load.

Traffic source (choose one):
  --iperf3-host HOST   Run "iperf3 -c HOST"
  --url URL            Run curl downloads against URL

Options:
  --iface IFACE        Interface to sample (default: default-route device)
  --streams N          Parallel streams (default: 4)
  --duration SEC       Load duration (default: 15)
  --idle SEC           Idle baseline before load; 0 disables (default: 5)
  --targets LIST       Ping targets for net-sample.sh
                       (default: gateway=auto,wan=1.1.1.1)
  --out DIR            Output directory
                       (default: $NETDIAG_HOME/loadtest/<host>-<utc>)
  -h, --help           Show this help

Examples:
  net-loadtest.sh --iperf3-host 100.64.0.7 --duration 20
  net-loadtest.sh --url https://example.net/100MB.bin --streams 4

Note:
  Use a large file or an endpoint that will not rate-limit you. Throughput
  is computed from bytes actually received during the load window.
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

is_number() { [[ ${1:-} =~ ^-?[0-9]+([.][0-9]+)?$ ]]; }

IFACE=""
IPERF3_HOST=""
URL=""
STREAMS=4
DURATION=15
IDLE=5
TARGETS="gateway=auto,wan=1.1.1.1"
OUT=""

while (($#)); do
    case $1 in
        --iface) IFACE=${2:?--iface needs a value}; shift 2 ;;
        --iperf3-host) IPERF3_HOST=${2:?--iperf3-host needs a value}; shift 2 ;;
        --url) URL=${2:?--url needs a value}; shift 2 ;;
        --streams) STREAMS=${2:?--streams needs a value}; shift 2 ;;
        --duration) DURATION=${2:?--duration needs a value}; shift 2 ;;
        --idle) IDLE=${2:?--idle needs a value}; shift 2 ;;
        --targets) TARGETS=${2:?--targets needs a value}; shift 2 ;;
        --out) OUT=${2:?--out needs a value}; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; die "unknown option: $1" ;;
    esac
done

is_number "$STREAMS" && ((STREAMS > 0)) || die "streams must be a positive integer"
is_number "$DURATION" && awk -v d="$DURATION" 'BEGIN{exit !(d>0)}' || die "duration must be positive"
is_number "$IDLE" || die "idle must be a number"
[[ -n $IPERF3_HOST || -n $URL ]] || die "choose --iperf3-host or --url"
[[ -z $IPERF3_HOST || -z $URL ]] || die "choose only one of --iperf3-host and --url"
[[ -x $NET_SAMPLE ]] || die "missing helper: $NET_SAMPLE"

[[ -n $IFACE ]] || IFACE=$(default_dev)
[[ -n $IFACE ]] || die "could not determine a default-route interface; use --iface"

BASE=${NETDIAG_HOME:-$HOME/.local/state/netdiag}
[[ -n $OUT ]] || OUT="$BASE/loadtest/$(hostname -s 2>/dev/null || hostname)-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$OUT"

printf 'loadtest: %s\n' "$OUT"
printf 'iface: %s  streams: %s  duration: %ss  idle: %ss\n' "$IFACE" "$STREAMS" "$DURATION" "$IDLE"

if [[ -n $URL ]]; then
    have curl || die "curl is required for --url"
    printf 'traffic: curl %s\n' "$URL"
else
    have iperf3 || die "iperf3 is required for --iperf3-host"
    printf 'traffic: iperf3 %s\n' "$IPERF3_HOST"
fi

# Idle baseline.
if awk -v i="$IDLE" 'BEGIN{exit !(i>0)}'; then
    "$NET_SAMPLE" --iface "$IFACE" --duration "$IDLE" --interval 0.2 \
        --targets "$TARGETS" --out "$OUT/idle" >"$OUT/idle-sample.log" 2>&1 || true
fi

# Start the load-phase sampler, then drive traffic.
"$NET_SAMPLE" --iface "$IFACE" --duration "$DURATION" --interval 0.5 \
    --targets "$TARGETS" --out "$OUT/load" >"$OUT/load-sample.log" 2>&1 &
SAMPLE_PID=$!

cleanup() {
    if [[ ${SAMPLE_PID:-0} -gt 0 ]]; then
        kill "$SAMPLE_PID" 2>/dev/null || true
    fi
    if [[ -n ${CURL_PIDS:-} ]]; then
        for pid in $CURL_PIDS; do kill "$pid" 2>/dev/null || true; done
    fi
}
trap cleanup EXIT INT TERM

sleep 0.5

if [[ -n $IPERF3_HOST ]]; then
    iperf3 -c "$IPERF3_HOST" -t "$DURATION" -P "$STREAMS" -f m \
        >"$OUT/iperf3.log" 2>&1 || true
    MBPS=$(awk '
        /receiver|sender/ {
            for (i=1; i<=NF; i++) {
                if ($i == "Mbits/sec") {
                    v = $(i-1) + 0
                    if (v > m) m = v
                }
            }
        }
        END {printf "%.1f", m + 0}
    ' "$OUT/iperf3.log")
    printf 'throughput: %s Mbit/s\n' "$MBPS"
else
    CURL_PIDS=""
    for i in $(seq 1 "$STREAMS"); do
        curl -sS -o /dev/null -L --max-time "$DURATION" \
            -w '%{size_download} %{time_total}\n' "$URL" \
            >"$OUT/curl-$i.txt" 2>"$OUT/curl-$i.err" &
        CURL_PIDS+=" $!"
    done
    for pid in $CURL_PIDS; do wait "$pid" 2>/dev/null || true; done
    CURL_PIDS=""

    read -r BYTES SECONDS_USED < <(
        awk '
            FNR == 1 {bytes += $1}
            {if ($2 > t) t = $2}
            END {printf "%.0f %.6f\n", bytes + 0, t + 0}
        ' "$OUT"/curl-*.txt 2>/dev/null || printf '0 0\n'
    )
    MBPS=$(awk -v b="$BYTES" -v s="$SECONDS_USED" \
        'BEGIN {if (s > 0) printf "%.1f", (b * 8 / 1e6) / s; else print "0.0"}')
    printf 'throughput: %s Mbit/s (%s bytes in %.2fs)\n' "$MBPS" "$BYTES" "$SECONDS_USED"
fi

wait "$SAMPLE_PID" 2>/dev/null || true
SAMPLE_PID=0

{
    printf 'iface=%s\n' "$IFACE"
    printf 'streams=%s\n' "$STREAMS"
    printf 'duration=%s\n' "$DURATION"
    printf 'idle=%s\n' "$IDLE"
    printf 'throughput_mbps=%s\n' "$MBPS"
    [[ -n $URL ]] && printf 'url=%s\n' "$URL"
    [[ -n $IPERF3_HOST ]] && printf 'iperf3_host=%s\n' "$IPERF3_HOST"
} >"$OUT/summary.env"

printf '\n'
if [[ -x $NET_REPORT ]]; then
    "$NET_REPORT" sample "$OUT/load"
elif [[ -f $NET_REPORT ]]; then
    python3 "$NET_REPORT" sample "$OUT/load"
fi

if [[ -d $OUT/idle ]]; then
    printf '\nIdle baseline: %s\n' "$OUT/idle"
    printf 'Compare with:  net-report.py sample %q\n' "$OUT/idle"
fi
printf 'Results: %s\n' "$OUT"
