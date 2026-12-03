#!/usr/bin/env python3
"""net-report.py - analyze net-sample output or compare net-snapshot runs.

Subcommands:
  sample DIR                 latency/loss and counter analysis for one sample
  compare BEFORE AFTER       diff two net-snapshot directories

Only the Python standard library is used.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import shlex
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path

TIME_RE = re.compile(r"time[=<]\s*([0-9.]+)\s*ms")
SUMMARY_RE = re.compile(r"(\d+)\s+packets transmitted,\s+(\d+)\s+(?:packets )?received")
LOSS_RE = re.compile(r"([0-9.]+)%\s+packet loss")
RTT_RE = re.compile(r"rtt\s+min/avg/max/mdev\s*=\s*([0-9.]+)/([0-9.]+)/([0-9.]+)/([0-9.]+)")


def eprint(*a: object) -> None:
    print(*a, file=sys.stderr)


def num(value: object, default: float = 0.0) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def percentile(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    if len(xs) == 1:
        return xs[0]
    k = (len(xs) - 1) * p / 100.0
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return xs[int(k)]
    return xs[lo] * (hi - k) + xs[hi] * (k - lo)


def mean_abs_deviation(xs: list[float]) -> float | None:
    if not xs:
        return None
    mean = statistics.fmean(xs)
    return sum(abs(x - mean) for x in xs) / len(xs)


@dataclass
class PingStats:
    name: str
    host: str
    sent: int = 0
    received: int = 0
    loss_pct: float = 0.0
    rtts: list[float] = field(default_factory=list)
    avg: float | None = None
    mdev: float | None = None

    @property
    def p95(self) -> float | None:
        return percentile(self.rtts, 95)

    @property
    def p99(self) -> float | None:
        return percentile(self.rtts, 99)

    @property
    def max(self) -> float | None:
        return max(self.rtts) if self.rtts else None


def parse_ping(path: Path, name: str, host: str) -> PingStats:
    stats = PingStats(name=name, host=host)
    sent = received = None
    loss = None
    avg = mdev = None

    try:
        text = path.read_text(errors="replace")
    except OSError:
        return stats

    for line in text.splitlines():
        m = TIME_RE.search(line)
        if m:
            stats.rtts.append(float(m.group(1)))
        m = SUMMARY_RE.search(line)
        if m:
            sent, received = int(m.group(1)), int(m.group(2))
        m = LOSS_RE.search(line)
        if m:
            loss = float(m.group(1))
        m = RTT_RE.search(line)
        if m:
            avg, mdev = float(m.group(2)), float(m.group(4))

    if sent is None:
        sent = len(stats.rtts)
    if received is None:
        received = len(stats.rtts)
    stats.sent = sent
    stats.received = received
    if loss is None:
        stats.loss_pct = 0.0 if sent == 0 else (sent - received) * 100.0 / sent
    else:
        stats.loss_pct = loss
    stats.avg = avg if avg is not None else (statistics.fmean(stats.rtts) if stats.rtts else None)
    stats.mdev = mdev if mdev is not None else mean_abs_deviation(stats.rtts)
    return stats


@dataclass
class CounterWindow:
    rx_bytes: float = 0.0
    rx_packets: float = 0.0
    rx_dropped: float = 0.0
    tx_dropped: float = 0.0
    rx_missed: float = 0.0
    softnet_dropped: float = 0.0
    softnet_time_squeeze: float = 0.0
    tcp_retrans: float = 0.0
    tcp_lost_retrans: float = 0.0
    tcp_timeouts: float = 0.0
    tcp_out_segs: float = 0.0
    carrier_changes: float = 0.0
    operstate_changes: int = 0
    duration_s: float = 0.0
    samples: int = 0

    @property
    def rx_gib(self) -> float:
        return self.rx_bytes / (1024.0 ** 3)

    @property
    def drops_per_gib(self) -> float:
        return self.rx_dropped / self.rx_gib if self.rx_gib else 0.0

    @property
    def misses_per_gib(self) -> float:
        return self.rx_missed / self.rx_gib if self.rx_gib else 0.0

    @property
    def retrans_per_1k(self) -> float:
        return self.tcp_retrans / self.tcp_out_segs * 1000.0 if self.tcp_out_segs else 0.0


def monotonic_delta(values: list[float]) -> float:
    total = 0.0
    prev: float | None = None
    for value in values:
        if prev is not None and value >= prev:
            total += value - prev
        prev = value
    return total


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name)


def read_targets(directory: Path) -> list[tuple[str, str]]:
    path = directory / "targets.tsv"
    targets: list[tuple[str, str]] = []
    if not path.exists():
        return targets
    for line in path.read_text(errors="replace").splitlines():
        if not line.strip():
            continue
        name, _, host = line.partition("\t")
        targets.append((name, host))
    return targets


def read_kv(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(errors="replace").splitlines():
        key, sep, value = line.partition("=")
        if sep:
            out[key.strip()] = value.strip()
    return out


def load_counters(directory: Path) -> CounterWindow:
    path = directory / "samples.csv"
    window = CounterWindow()
    if not path.exists():
        return window
    with path.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        return window

    def series(key: str) -> list[float]:
        return [num(row.get(key)) for row in rows]

    window.samples = len(rows)
    window.rx_bytes = monotonic_delta(series("rx_bytes"))
    window.rx_packets = monotonic_delta(series("rx_packets"))
    window.rx_dropped = monotonic_delta(series("rx_dropped"))
    window.tx_dropped = monotonic_delta(series("tx_dropped"))
    window.rx_missed = monotonic_delta(series("rx_missed"))
    window.softnet_dropped = monotonic_delta(series("softnet_dropped"))
    window.softnet_time_squeeze = monotonic_delta(series("softnet_time_squeeze"))
    window.tcp_retrans = monotonic_delta(series("tcp_retrans"))
    window.tcp_lost_retrans = monotonic_delta(series("tcp_lost_retrans"))
    window.tcp_timeouts = monotonic_delta(series("tcp_timeouts"))
    window.tcp_out_segs = monotonic_delta(series("tcp_out_segs"))
    window.carrier_changes = monotonic_delta(series("carrier_changes"))

    states = [row.get("operstate", "") for row in rows]
    window.operstate_changes = sum(1 for a, b in zip(states, states[1:]) if a != b)

    first_ts = num(rows[0].get("ts"))
    last_ts = num(rows[-1].get("ts"))
    window.duration_s = max(0.0, last_ts - first_ts)
    return window


def fmt(value: float | None, places: int = 2) -> str:
    if value is None:
        return "-"
    return f"{value:.{places}f}"


def analyze_sample(directory: Path, args: argparse.Namespace) -> dict[str, object]:
    if not directory.is_dir():
        raise SystemExit(f"net-report.py: not a directory: {directory}")

    meta = read_kv(directory / "meta.txt")
    counters = load_counters(directory)
    targets = [parse_ping(directory / "pings" / f"{safe_name(name)}.log", name, host)
               for name, host in read_targets(directory)]

    # net-sample safe_name() replaces every non [A-Za-z0-9_.-] with "_".
    if not targets:
        for path in sorted((directory / "pings").glob("*.log")):
            targets.append(parse_ping(path, path.stem, "?"))

    findings: list[str] = []
    gateway = next((t for t in targets if t.name == "gateway"), None)
    wan = next((t for t in targets if t.name in {"wan", "internet"}), None)

    for t in targets:
        if t.sent and t.loss_pct > args.max_loss:
            findings.append(f"{t.name} ({t.host}): {t.loss_pct:.2f}% loss")
        if t.mdev is not None and t.mdev > args.max_jitter:
            findings.append(f"{t.name} ({t.host}): jitter {t.mdev:.2f} ms")

    if gateway and gateway.loss_pct > args.max_loss:
        findings.append("loss is present on the local/LAN path (gateway)")
    elif wan and wan.loss_pct > args.max_loss:
        findings.append("loss is present on the upstream/WAN path")
    else:
        for t in targets:
            if t is gateway or t is wan:
                continue
            if t.sent and t.loss_pct > args.max_loss:
                findings.append(f"loss is specific to {t.name} ({t.host}); likely overlay/path")

    if counters.rx_gib >= args.min_rx_gib:
        if counters.misses_per_gib > args.max_miss_per_gib:
            findings.append(
                f"NIC RX ring overruns: {counters.rx_missed:.0f} misses "
                f"({counters.misses_per_gib:.2f}/GiB)"
            )
        if counters.drops_per_gib > 0:
            findings.append(
                f"interface rx_dropped: {counters.rx_dropped:.0f} "
                f"({counters.drops_per_gib:.2f}/GiB)"
            )
    if counters.softnet_dropped > 0:
        findings.append(f"kernel softnet backlog drops: {counters.softnet_dropped:.0f}")
    if counters.retrans_per_1k > args.max_retrans_per_1k:
        findings.append(
            f"TCP retransmits: {counters.retrans_per_1k:.2f} per 1000 outbound segments"
        )
    if counters.carrier_changes > 0:
        findings.append(f"link carrier changed {counters.carrier_changes:.0f} time(s)")
    if counters.operstate_changes > 0:
        findings.append(f"operstate changed {counters.operstate_changes} time(s)")
    if not findings:
        findings.append(
            f"no loss above {args.max_loss:.2f}% and no jitter above {args.max_jitter:.2f} ms"
        )

    payload: dict[str, object] = {
        "directory": str(directory),
        "host": meta.get("host", "?"),
        "iface": meta.get("iface", "?"),
        "duration_s": counters.duration_s,
        "samples": counters.samples,
        "counters": {
            "rx_gib": counters.rx_gib,
            "rx_packets": counters.rx_packets,
            "rx_dropped": counters.rx_dropped,
            "rx_missed": counters.rx_missed,
            "drops_per_gib": counters.drops_per_gib,
            "misses_per_gib": counters.misses_per_gib,
            "softnet_dropped": counters.softnet_dropped,
            "softnet_time_squeeze": counters.softnet_time_squeeze,
            "tcp_retrans": counters.tcp_retrans,
            "tcp_out_segs": counters.tcp_out_segs,
            "retrans_per_1k": counters.retrans_per_1k,
            "carrier_changes": counters.carrier_changes,
        },
        "targets": [
            {
                "name": t.name,
                "host": t.host,
                "sent": t.sent,
                "received": t.received,
                "loss_pct": t.loss_pct,
                "avg_ms": t.avg,
                "mdev_ms": t.mdev,
                "p95_ms": t.p95,
                "p99_ms": t.p99,
                "max_ms": t.max,
            }
            for t in targets
        ],
        "findings": findings,
    }

    if args.json:
        print(json.dumps(payload, indent=2))
        return payload

    print(f"Sample:   {directory}")
    print(f"Host:     {payload['host']}   Iface: {payload['iface']}")
    print(f"Window:   {counters.duration_s:.1f}s   Samples: {counters.samples}")
    print()
    print("Interface counters (window):")
    gib = counters.rx_gib
    gib_text = f"{gib:.4f}" if 0 < gib < 0.01 else f"{gib:.2f}"
    print(f"  RX:              {gib_text} GiB / {counters.rx_packets:.0f} packets")
    print(f"  rx_dropped:      {counters.rx_dropped:.0f}  ({counters.drops_per_gib:.2f}/GiB)")
    print(f"  rx_missed:       {counters.rx_missed:.0f}  ({counters.misses_per_gib:.2f}/GiB)")
    print(f"  softnet drops:   {counters.softnet_dropped:.0f}   "
          f"time_squeeze: {counters.softnet_time_squeeze:.0f}")
    print(f"  TCP retrans:     {counters.tcp_retrans:.0f} / {counters.tcp_out_segs:.0f} out segs "
          f"= {counters.retrans_per_1k:.2f}/1k")
    print(f"  carrier changes: {counters.carrier_changes:.0f}")
    print()
    print("Latency / loss:")
    header = f"  {'TARGET':<12} {'HOST':<20} {'SENT':>6} {'RECV':>6} {'LOSS%':>7} {'AVG':>7} {'MDEV':>7} {'P95':>7} {'P99':>7} {'MAX':>7}"
    print(header)
    for t in targets:
        print(
            f"  {t.name:<12} {t.host:<20} {t.sent:>6} {t.received:>6} "
            f"{t.loss_pct:>7.2f} {fmt(t.avg):>7} {fmt(t.mdev):>7} "
            f"{fmt(t.p95):>7} {fmt(t.p99):>7} {fmt(t.max):>7}"
        )
    print()
    print("Findings:")
    for finding in findings:
        print(f"  - {finding}")
    return payload


def load_metrics(directory: Path) -> dict[str, object]:
    json_path = directory / "metrics.json"
    if json_path.exists():
        return json.loads(json_path.read_text())
    env_path = directory / "metrics.env"
    if not env_path.exists():
        raise SystemExit(f"net-report.py: no metrics.json/metrics.env in {directory}")
    out: dict[str, object] = {}
    for line in env_path.read_text(errors="replace").splitlines():
        key, sep, raw = line.partition("=")
        if not sep:
            continue
        try:
            parts = shlex.split(raw)
            out[key] = parts[0] if parts else ""
        except ValueError:
            out[key] = raw
    return out


COMPARE_KEYS: list[tuple[str, str]] = [
    ("iface", "iface"),
    ("driver", "driver"),
    ("driver_version", "driver version"),
    ("firmware", "firmware"),
    ("operstate", "operstate"),
    ("speed_mbps", "speed Mbps"),
    ("mtu", "mtu"),
    ("ring_rx", "ring rx"),
    ("ring_tx", "ring tx"),
    ("channels_rx", "rx queues"),
    ("channels_tx", "tx queues"),
    ("eee", "eee"),
    ("aspm", "aspm"),
    ("cpu_governor", "cpu governor"),
    ("irq_affinity", "irq affinity"),
    ("net_core_netdev_max_backlog", "netdev_max_backlog"),
    ("net_core_netdev_budget", "netdev_budget"),
    ("net_core_netdev_budget_usecs", "netdev_budget_usecs"),
    ("net_core_dev_weight", "dev_weight"),
    ("net_ipv4_tcp_congestion_control", "tcp_congestion_control"),
    ("net_core_default_qdisc", "default_qdisc"),
    ("rx_dropped", "rx_dropped (cumulative)"),
    ("rx_missed", "rx_missed (cumulative)"),
    ("softnet_dropped", "softnet dropped (cumulative)"),
    ("softnet_time_squeeze", "time_squeeze (cumulative)"),
    ("tcp_retrans_segs", "tcp retrans (cumulative)"),
    ("tcp_out_segs", "tcp out segs (cumulative)"),
]


def show_value(value: object) -> str:
    if value is None or value == "":
        return "-"
    if isinstance(value, (int, float)) and value == -1:
        return "?"
    if isinstance(value, float):
        return f"{value:.3g}"
    return str(value)


def compare(before: Path, after: Path, as_json: bool) -> dict[str, object]:
    a = load_metrics(before)
    b = load_metrics(after)

    rows: list[dict[str, object]] = []
    seen: set[str] = set()
    for key, label in COMPARE_KEYS:
        seen.add(key)
        va, vb = a.get(key), b.get(key)
        delta: object = None
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
            delta = vb - va
        rows.append({"key": key, "label": label, "before": va, "after": vb, "delta": delta})
    for key in sorted((set(a) | set(b)) - seen):
        va, vb = a.get(key), b.get(key)
        delta = None
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
            delta = vb - va
        rows.append({"key": key, "label": key, "before": va, "after": vb, "delta": delta})

    payload = {
        "before": str(before),
        "after": str(after),
        "before_timestamp": a.get("timestamp"),
        "after_timestamp": b.get("timestamp"),
        "rows": rows,
    }

    if as_json:
        print(json.dumps(payload, indent=2))
        return payload

    print(f"Before: {before}  ({a.get('timestamp', '?')})")
    print(f"After:  {after}  ({b.get('timestamp', '?')})")
    if a.get("iface") != b.get("iface"):
        print("WARNING: interface changed; the diff may not be comparable.")
    if a.get("driver") != b.get("driver"):
        print("WARNING: driver changed; the diff may not be comparable.")
    print()
    print(f"{'METRIC':<32} {'BEFORE':<20} {'AFTER':<20} {'DELTA':>12}")
    for row in rows:
        delta = row["delta"]
        delta_text = "-" if delta is None else f"{delta:+.6g}"
        print(
            f"{str(row['label']):<32} {show_value(row['before']):<20} "
            f"{show_value(row['after']):<20} {delta_text:>12}"
        )
    return payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Analyze net-sample output or compare net-snapshot runs.",
    )
    sub = parser.add_subparsers(dest="cmd")

    p_sample = sub.add_parser("sample", help="analyze one net-sample directory")
    p_sample.add_argument("dir", type=Path)
    p_sample.add_argument("--max-loss", type=float, default=0.1, metavar="PCT",
                          help="flag loss above this percent (default 0.1)")
    p_sample.add_argument("--max-jitter", type=float, default=5.0, metavar="MS",
                          help="flag jitter (mdev) above this many ms (default 5)")
    p_sample.add_argument("--max-miss-per-gib", type=float, default=5.0,
                          help="flag NIC rx_missed above this per GiB (default 5)")
    p_sample.add_argument("--max-retrans-per-1k", type=float, default=5.0,
                          help="flag TCP retransmits above this per 1000 out segs (default 5)")
    p_sample.add_argument("--min-rx-gib", type=float, default=0.01,
                          help="only compute per-GiB drop rates above this RX volume (default 0.01)")
    p_sample.add_argument("--json", action="store_true")

    p_compare = sub.add_parser("compare", help="diff two net-snapshot directories")
    p_compare.add_argument("before", type=Path)
    p_compare.add_argument("after", type=Path)
    p_compare.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str]) -> int:
    # Allow "net-report.py DIR" as shorthand for "net-report.py sample DIR".
    if len(argv) >= 2 and argv[1] not in {"sample", "compare", "-h", "--help"}:
        argv = [argv[0], "sample", *argv[1:]]

    parser = build_parser()
    args = parser.parse_args(argv[1:])
    if args.cmd is None:
        parser.print_help()
        return 2
    if args.cmd == "sample":
        analyze_sample(args.dir, args)
    elif args.cmd == "compare":
        compare(args.before, args.after, args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
