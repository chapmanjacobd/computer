#!/usr/bin/env python3
"""net-sample.py - sample latency/loss and interface counters over time.

Produces a directory that net-report.py can analyze:

    samples.csv   cumulative counters once per interval
    pings/*.log   ping -D output per target (per-packet timestamps)
    targets.tsv   name<TAB>host
    meta.txt      parameters and host identity

Only the Python standard library is used. ping and ethtool are required.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PROG = "net-sample.py"
SYS_NET = Path("/sys/class/net")
NUMBER_RE = re.compile(r"^-?[0-9]+([.][0-9]+)?$")
HEADER = (
    "ts,iface,operstate,carrier_changes,speed_mbps,rx_bytes,tx_bytes,"
    "rx_packets,tx_packets,rx_errors,tx_errors,rx_dropped,tx_dropped,"
    "rx_missed,softnet_dropped,softnet_time_squeeze,tcp_retrans,"
    "tcp_lost_retrans,tcp_timeouts,tcp_out_segs"
)


def eprint(*args: object) -> None:
    print(*args, file=sys.stderr)


def die(message: str) -> None:
    eprint(f"{PROG}: {message}")
    raise SystemExit(1)


def have(command: str) -> bool:
    return shutil.which(command) is not None


def capture(argv: list[str]) -> str:
    try:
        result = subprocess.run(argv, text=True, capture_output=True, check=False)
    except OSError:
        return ""
    return result.stdout


def default_dev() -> str:
    try:
        routes = json.loads(capture(["ip", "-j", "route", "show", "default"]))
    except (json.JSONDecodeError, IndexError, TypeError):
        routes = []
    if routes and isinstance(routes[0], dict) and routes[0].get("dev"):
        return str(routes[0]["dev"])

    tokens = capture(["ip", "route", "show", "default"]).split()
    for index, token in enumerate(tokens[:-1]):
        if token == "dev":
            return tokens[index + 1]
    return ""


def default_gw() -> str:
    tokens = capture(["ip", "route", "show", "default"]).split()
    for index, token in enumerate(tokens[:-1]):
        if token == "via":
            return tokens[index + 1]
    return ""


def read_text(path: str | Path) -> str:
    try:
        return Path(path).read_text(errors="replace").strip()
    except OSError:
        return ""


def is_number(value: object) -> bool:
    return bool(NUMBER_RE.match(str(value)))


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name)


def stat_value(iface: str, name: str) -> str:
    return read_text(SYS_NET / iface / "statistics" / name) or "0"


def ethtool_stat(iface: str, key: str) -> str:
    for line in capture(["ethtool", "-S", iface]).splitlines():
        fields = line.split()
        if len(fields) > 1 and fields[0] == f"{key}:":
            return fields[1]
    return ""


def softnet_totals() -> tuple[int, int]:
    dropped = 0
    time_squeeze = 0
    try:
        lines = Path("/proc/net/softnet_stat").read_text(errors="replace").splitlines()
    except OSError:
        return 0, 0
    for line in lines:
        fields = line.split()
        if len(fields) < 3:
            continue
        dropped += int(fields[1], 16)
        time_squeeze += int(fields[2], 16)
    return dropped, time_squeeze


def nstat_values() -> tuple[int, int, int, int]:
    values = {
        "TcpRetransSegs": 0,
        "TcpExtTCPLostRetransmit": 0,
        "TcpExtTCPTimeouts": 0,
        "TcpOutSegs": 0,
    }
    for line in capture(["nstat", "-az"]).splitlines():
        fields = line.split()
        if len(fields) > 1 and fields[0] in values:
            try:
                values[fields[0]] = int(fields[1])
            except ValueError:
                values[fields[0]] = 0
    return (
        values["TcpRetransSegs"],
        values["TcpExtTCPLostRetransmit"],
        values["TcpExtTCPTimeouts"],
        values["TcpOutSegs"],
    )


def host_name() -> str:
    name = capture(["hostname"]).strip()
    if not name:
        name = capture(["uname", "-n"]).strip()
    fqdn = capture(["hostname", "-f"]).strip()
    if fqdn and fqdn not in ("localhost", "localhost.localdomain"):
        name = fqdn
    return name


def utc_stamp() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def sample_counters(iface: str, timestamp: str) -> str:
    operstate = read_text(SYS_NET / iface / "operstate")
    speed = read_text(SYS_NET / iface / "speed")
    carrier = read_text(SYS_NET / iface / "carrier_changes")
    if not is_number(speed):
        speed = "-1"
    if not is_number(carrier):
        carrier = "0"

    rx_missed = ethtool_stat(iface, "rx_missed") or "0"
    soft_drop, soft_tsq = softnet_totals()
    tcp_retrans, tcp_lost, tcp_timeouts, tcp_out = nstat_values()

    fields = [
        timestamp,
        iface,
        operstate,
        carrier,
        speed,
        stat_value(iface, "rx_bytes"),
        stat_value(iface, "tx_bytes"),
        stat_value(iface, "rx_packets"),
        stat_value(iface, "tx_packets"),
        stat_value(iface, "rx_errors"),
        stat_value(iface, "tx_errors"),
        stat_value(iface, "rx_dropped"),
        stat_value(iface, "tx_dropped"),
        rx_missed,
        str(soft_drop),
        str(soft_tsq),
        str(tcp_retrans),
        str(tcp_lost),
        str(tcp_timeouts),
        str(tcp_out),
    ]
    return ",".join(fields)


def parse_targets(spec: str, gateway: str) -> list[tuple[str, str]]:
    if not spec:
        return [("gateway", gateway), ("wan", "1.1.1.1")]

    targets: list[tuple[str, str]] = []
    for item in spec.split(","):
        if not item:
            continue
        name, sep, host = item.partition("=")
        if not sep:
            host = name
        if host == "auto":
            host = gateway
        if not host:
            die(f"target '{name}' has no host")
        targets.append((name, host))
    if not targets:
        die("no targets")
    return targets


def utc_name() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Sample latency, loss and interface counters over a fixed duration.\n"
            "Output is analyzable with net-report.py."
        ),
        epilog=(
            "Environment:\n"
            "  NETDIAG_HOME      Base directory for outputs\n"
            "                    (default: ~/.local/state/netdiag)\n"
            "\n"
            "Examples:\n"
            "  net-sample.py --duration 600 --interval 1\n"
            "  net-sample.py --duration 300 "
            "--targets gateway=auto,wan=1.1.1.1,peer=100.64.0.7"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--iface", help="interface to sample (default: default-route device)")
    parser.add_argument("--duration", default="300", metavar="SEC",
                        help="total duration (default 300)")
    parser.add_argument("--interval", default="1", metavar="SEC",
                        help="sampling interval (default 1; ping may need >= 0.2)")
    parser.add_argument("--targets", default="", metavar="LIST",
                        help="comma-separated name=host entries; 'auto' means the gateway")
    parser.add_argument("--out", type=Path, help="output directory")
    args = parser.parse_args(argv)

    if not is_number(args.duration):
        die("duration must be a number")
    if not is_number(args.interval):
        die("interval must be a number")
    if not have("ping"):
        die("ping is required")
    if not have("ethtool"):
        die("ethtool is required")

    duration = float(args.duration)
    interval = float(args.interval)

    iface = args.iface or default_dev()
    if not iface:
        die("could not determine a default-route interface; use --iface")
    if not (SYS_NET / iface).is_dir():
        die(f"no such interface: {iface}")

    base = Path(os.environ.get("NETDIAG_HOME") or Path.home() / ".local/state/netdiag")
    out = args.out or base / "samples" / f"{host_name().split('.')[0]}-{utc_name()}"
    (out / "pings").mkdir(parents=True, exist_ok=True)

    gateway = default_gw()
    targets = parse_targets(args.targets, gateway)

    if subprocess.run(
        ["ping", "-n", "-i", str(interval), "-c", "1", "-W", "1", "127.0.0.1"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    ).returncode != 0:
        eprint(f"{PROG}: interval {interval:g} not permitted; falling back to 1s")
        interval = 1.0

    ping_d = subprocess.run(
        ["ping", "-D", "-n", "-c", "1", "-W", "1", "127.0.0.1"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    ).returncode == 0

    count = int(duration / interval + 0.999) if interval else 0

    (out / "meta.txt").write_text(
        f"host={host_name()}\n"
        f"iface={iface}\n"
        f"duration={args.duration}\n"
        f"interval={interval:g}\n"
        f"started={utc_stamp()}\n"
        f"ping_d={int(ping_d)}\n"
        f"targets={args.targets}\n"
    )

    (out / "targets.tsv").write_text(
        "".join(f"{name}\t{host}\n" for name, host in targets)
    )

    pings: list[subprocess.Popen[bytes]] = []
    try:
        for name, host in targets:
            ping_args = ["-n", "-i", str(interval), "-c", str(count), "-W", "2"]
            if ping_d:
                ping_args.insert(0, "-D")
            log_path = out / "pings" / f"{safe_name(name)}.log"
            with log_path.open("wb") as log:
                pings.append(
                    subprocess.Popen(
                        ["ping", *ping_args, host],
                        stdout=log,
                        stderr=subprocess.STDOUT,
                    )
                )

        with (out / "samples.csv").open("w", newline="") as handle:
            handle.write(HEADER + "\n")
            for index in range(count + 1):
                now = time.time_ns()
                timestamp = f"{now // 1_000_000_000}.{now % 1_000_000_000:09d}"
                handle.write(sample_counters(iface, timestamp) + "\n")
                handle.flush()
                if index < count:
                    time.sleep(interval)

        for process in pings:
            process.wait()
    finally:
        for process in pings:
            if process.poll() is None:
                process.terminate()
        for process in pings:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()

    window = counter_window(out / "samples.csv")
    with (out / "meta.txt").open("a") as handle:
        handle.write(
            f"rx_MiB={window['rx_MiB']:.1f}\n"
            f"rx_dropped={window['rx_dropped']}\n"
            f"rx_missed={window['rx_missed']}\n"
            f"softnet_dropped={window['softnet_dropped']}\n"
            f"time_squeeze={window['time_squeeze']}\n"
            f"tcp_retrans={window['tcp_retrans']}\n"
            f"tcp_out_segs={window['tcp_out_segs']}\n"
            f"samples={window['samples']}\n"
        )

    print(f"sample: {out}")
    print(
        f"window: {duration:g}s, {window['samples']} samples, "
        f"{window['rx_MiB']:.1f} MiB rx"
    )
    print(
        f"counters: rx_dropped={window['rx_dropped']} "
        f"rx_missed={window['rx_missed']} "
        f"softnet_dropped={window['softnet_dropped']} "
        f"time_squeeze={window['time_squeeze']} "
        f"tcp_retrans={window['tcp_retrans']}/{window['tcp_out_segs']}"
    )
    print(f"next: net-report.py sample {out}")
    return 0


def counter_window(path: Path) -> dict[str, Any]:
    with path.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    keys = (
        "rx_bytes",
        "rx_dropped",
        "rx_missed",
        "softnet_dropped",
        "softnet_time_squeeze",
        "tcp_retrans",
        "tcp_out_segs",
    )
    window: dict[str, Any] = {key: 0 for key in keys}
    window["samples"] = len(rows)
    window["rx_MiB"] = 0.0
    if not rows:
        return window

    def number(row: dict[str, str], key: str) -> int:
        try:
            return int(float(row.get(key, "0") or 0))
        except ValueError:
            return 0

    for key in keys:
        delta = number(rows[-1], key) - number(rows[0], key)
        window[key] = max(0, delta)
    window["time_squeeze"] = window["softnet_time_squeeze"]
    window["rx_MiB"] = window["rx_bytes"] / 1048576
    return window


def _interrupt(signum: int, frame: object) -> None:
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _interrupt)
    try:
        raise SystemExit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        raise SystemExit(130) from None
