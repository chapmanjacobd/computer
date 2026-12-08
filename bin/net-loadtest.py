#!/usr/bin/env python3
"""net-loadtest.py - measure throughput and latency under load.

Uses iperf3 or curl for traffic, and net-sample.py for the latency/counter
time series. No assumptions about the NIC driver or interface name.

Only the Python standard library is used; curl or iperf3 is needed for the
traffic phase.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

PROG = "net-loadtest.py"
SCRIPT_DIR = Path(__file__).resolve().parent
NET_SAMPLE = SCRIPT_DIR / "net-sample.py"
NET_REPORT = SCRIPT_DIR / "net-report.py"
NUMBER_RE = re.compile(r"^-?[0-9]+([.][0-9]+)?$")
MBITS_RE = re.compile(r"([0-9.]+)\s+Mbits/sec")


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


def is_number(value: str) -> bool:
    return bool(NUMBER_RE.match(value))


def host_short() -> str:
    name = capture(["hostname", "-s"]).strip()
    return name or capture(["hostname"]).strip()


def utc_name() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def start_sampler(iface: str, duration: str, interval: str, targets: str,
                  out: Path, log_path: Path) -> subprocess.Popen[bytes]:
    log = log_path.open("wb")
    try:
        return subprocess.Popen(
            [
                sys.executable, str(NET_SAMPLE),
                "--iface", iface,
                "--duration", duration,
                "--interval", interval,
                "--targets", targets,
                "--out", str(out),
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    finally:
        log.close()


def iperf_throughput(path: Path) -> float:
    best = 0.0
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return 0.0
    for line in lines:
        if "receiver" not in line and "sender" not in line:
            continue
        for match in MBITS_RE.finditer(line):
            try:
                best = max(best, float(match.group(1)))
            except ValueError:
                continue
    return best


def curl_throughput(output_dir: Path) -> tuple[int, float]:
    total_bytes = 0.0
    max_seconds = 0.0
    for path in sorted(output_dir.glob("curl-*.txt")):
        try:
            lines = path.read_text(errors="replace").splitlines()
        except OSError:
            continue
        for index, line in enumerate(lines):
            fields = line.split()
            if index == 0 and fields:
                try:
                    total_bytes += float(fields[0])
                except ValueError:
                    pass
            if len(fields) > 1:
                try:
                    max_seconds = max(max_seconds, float(fields[1]))
                except ValueError:
                    pass
    return int(total_bytes), max_seconds


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Measure throughput plus latency and interface counters under load.\n"
            "Traffic comes from iperf3 or curl; net-sample.py records the time series."
        ),
        epilog=(
            "Examples:\n"
            "  net-loadtest.py --iperf3-host 100.64.0.7 --duration 20\n"
            "  net-loadtest.py --url https://example.net/100MB.bin --streams 4\n"
            "\n"
            "Note:\n"
            "  Use a large file or an endpoint that will not rate-limit you.\n"
            "  Throughput is computed from bytes actually received during the load window."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--iface", help="interface to sample (default: default-route device)")
    parser.add_argument("--iperf3-host", help="run iperf3 -c HOST")
    parser.add_argument("--url", help="run curl downloads against URL")
    parser.add_argument("--streams", default="4", metavar="N",
                        help="parallel streams (default 4)")
    parser.add_argument("--duration", default="15", metavar="SEC",
                        help="load duration (default 15)")
    parser.add_argument("--idle", default="5", metavar="SEC",
                        help="idle baseline before load; 0 disables (default 5)")
    parser.add_argument("--targets", default="gateway=auto,wan=1.1.1.1", metavar="LIST",
                        help="ping targets for net-sample.py")
    parser.add_argument("--out", type=Path, help="output directory")
    args = parser.parse_args(argv)

    if not re.fullmatch(r"[1-9][0-9]*", args.streams):
        die("streams must be a positive integer")
    if not is_number(args.duration) or float(args.duration) <= 0:
        die("duration must be positive")
    if not is_number(args.idle):
        die("idle must be a number")
    if not args.iperf3_host and not args.url:
        die("choose --iperf3-host or --url")
    if args.iperf3_host and args.url:
        die("choose only one of --iperf3-host and --url")
    if not NET_SAMPLE.is_file():
        die(f"missing helper: {NET_SAMPLE}")

    iface = args.iface or default_dev()
    if not iface:
        die("could not determine a default-route interface; use --iface")

    base = Path(os.environ.get("NETDIAG_HOME") or Path.home() / ".local/state/netdiag")
    out = args.out or base / "loadtest" / f"{host_short()}-{utc_name()}"
    out.mkdir(parents=True, exist_ok=True)

    print(f"loadtest: {out}")
    print(
        f"iface: {iface}  streams: {args.streams}  "
        f"duration: {args.duration}s  idle: {args.idle}s"
    )

    if args.url:
        if not have("curl"):
            die("curl is required for --url")
        print(f"traffic: curl {args.url}")
    else:
        if not have("iperf3"):
            die("iperf3 is required for --iperf3-host")
        print(f"traffic: iperf3 {args.iperf3_host}")

    if float(args.idle) > 0:
        idle_log = (out / "idle-sample.log").open("wb")
        try:
            subprocess.run(
                [
                    sys.executable, str(NET_SAMPLE),
                    "--iface", iface,
                    "--duration", args.idle,
                    "--interval", "0.2",
                    "--targets", args.targets,
                    "--out", str(out / "idle"),
                ],
                stdout=idle_log,
                stderr=subprocess.STDOUT,
                check=False,
            )
        finally:
            idle_log.close()

    sampler = start_sampler(
        iface, args.duration, "0.5", args.targets, out / "load", out / "load-sample.log"
    )
    curl_pids: list[subprocess.Popen[bytes]] = []

    try:
        time.sleep(0.5)
        if args.iperf3_host:
            with (out / "iperf3.log").open("wb") as log:
                subprocess.run(
                    [
                        "iperf3", "-c", args.iperf3_host,
                        "-t", args.duration,
                        "-P", args.streams,
                        "-f", "m",
                    ],
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    check=False,
                )
            mbps = f"{iperf_throughput(out / 'iperf3.log'):.1f}"
            print(f"throughput: {mbps} Mbit/s")
        else:
            for index in range(1, int(args.streams) + 1):
                with (out / f"curl-{index}.txt").open("wb") as stdout, \
                        (out / f"curl-{index}.err").open("wb") as stderr:
                    curl_pids.append(
                        subprocess.Popen(
                            [
                                "curl", "-sS", "-o", "/dev/null", "-L",
                                "--max-time", args.duration,
                                "-w", "%{size_download} %{time_total}\\n",
                                args.url or "",
                            ],
                            stdout=stdout,
                            stderr=stderr,
                        )
                    )
            for process in curl_pids:
                process.wait()
            curl_pids = []

            total_bytes, seconds = curl_throughput(out)
            mbps = f"{total_bytes * 8 / 1e6 / seconds:.1f}" if seconds > 0 else "0.0"
            print(
                f"throughput: {mbps} Mbit/s "
                f"({total_bytes} bytes in {seconds:.2f}s)"
            )

        sampler.wait()
    finally:
        if sampler.poll() is None:
            sampler.terminate()
        for process in curl_pids:
            if process.poll() is None:
                process.terminate()
        try:
            sampler.wait(timeout=10)
        except subprocess.TimeoutExpired:
            sampler.kill()
        for process in curl_pids:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()

    (out / "summary.env").write_text(
        f"iface={iface}\n"
        f"streams={args.streams}\n"
        f"duration={args.duration}\n"
        f"idle={args.idle}\n"
        f"throughput_mbps={mbps}\n"
        + (f"url={args.url}\n" if args.url else "")
        + (f"iperf3_host={args.iperf3_host}\n" if args.iperf3_host else "")
    )

    print()
    if NET_REPORT.is_file():
        subprocess.run(
            [sys.executable, str(NET_REPORT), "sample", str(out / "load")],
            check=False,
        )
    else:
        eprint(f"{PROG}: missing helper: {NET_REPORT}")

    if (out / "idle").is_dir():
        print()
        print(f"Idle baseline: {out / 'idle'}")
        print(f"Compare with:  net-report.py sample {out / 'idle'}")
    print(f"Results: {out}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        raise SystemExit(130) from None
