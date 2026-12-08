#!/usr/bin/env python3
"""net-snapshot.py - collect a read-only network snapshot for later analysis.

The snapshot is intentionally facts-only: link/driver state, counters, routes,
DNS, NAPI/softnet, qdiscs, logs. It does not guess at causes.

Only the Python standard library is used.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PROG = "net-snapshot.py"
SYS_NET = Path("/sys/class/net")
SYSCTL_KEYS = (
    "net.core.netdev_max_backlog",
    "net.core.netdev_budget",
    "net.core.netdev_budget_usecs",
    "net.core.dev_weight",
    "net.ipv4.tcp_congestion_control",
    "net.core.default_qdisc",
    "net.core.rmem_max",
    "net.core.wmem_max",
)
NUMBER_RE = re.compile(r"^-?[0-9]+([.][0-9]+)?$")
ASPM_RE = re.compile(r"ASPM [^;]+")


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


def to_number(value: str) -> int | float:
    return float(value) if "." in value else int(value)


def stat_value(iface: str, name: str) -> str:
    value = read_text(SYS_NET / iface / "statistics" / name)
    return value or "0"


def ethtool_stat(iface: str, key: str) -> str:
    if not have("ethtool"):
        return ""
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


def nstat_value(key: str) -> str:
    if not have("nstat"):
        return ""
    for line in capture(["nstat", "-az"]).splitlines():
        fields = line.split()
        if len(fields) > 1 and fields[0] == key:
            return fields[1]
    return ""


def ethtool_current(iface: str, mode: str, key: str) -> str:
    if not have("ethtool"):
        return ""
    current = False
    for line in capture(["ethtool", mode, iface]).splitlines():
        if "Current hardware settings" in line:
            current = True
            continue
        if not current:
            continue
        fields = line.split()
        if len(fields) > 1 and fields[0] == f"{key}:":
            return fields[1]
    return ""


def pci_address(iface: str) -> str:
    device = SYS_NET / iface / "device"
    if not device.exists():
        return ""
    return Path(os.path.realpath(device)).name


def irq_affinity(iface: str, read_proc: bool = True) -> str:
    proc_interrupts = Path("/proc/interrupts")
    if not read_proc:
        return ""
    try:
        lines = proc_interrupts.read_text(errors="replace").splitlines()
    except OSError:
        return ""
    parts: list[str] = []
    for line in lines:
        if iface not in line:
            continue
        fields = line.split()
        if not fields:
            continue
        irq = fields[0].rstrip(":")
        affinity = read_text(f"/proc/irq/{irq}/smp_affinity_list")
        if affinity:
            parts.append(f"{irq}:{affinity}")
    return " ".join(parts)


def aspm_state(sudo: list[str], pci: str) -> str:
    if not pci or not have("lspci"):
        return ""
    output = capture([*sudo, "lspci", "-vv", "-s", pci])
    for line in output.splitlines():
        if "LnkCtl:" in line:
            match = ASPM_RE.search(line)
            if match:
                return match.group(0)
            break
    return ""


def host_name() -> str:
    name = capture(["hostname"]).strip()
    if not name:
        name = capture(["uname", "-n"]).strip()
    fqdn = capture(["hostname", "-f"]).strip()
    if fqdn and fqdn not in ("localhost", "localhost.localdomain"):
        name = fqdn
    return name


def distro_name() -> str:
    try:
        lines = Path("/etc/os-release").read_text(errors="replace").splitlines()
    except OSError:
        return ""
    for line in lines:
        if line.startswith("PRETTY_NAME="):
            value = line.split("=", 1)[1]
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            return value
    return ""


def cpu_model() -> str:
    try:
        lines = Path("/proc/cpuinfo").read_text(errors="replace").splitlines()
    except OSError:
        return ""
    for line in lines:
        if line.startswith("model name"):
            return line.split(":", 1)[1].strip() if ":" in line else ""
    return ""


def sysctl_value(key: str) -> str:
    return capture(["sysctl", "-n", key]).strip()


def sudo_prefix(use_sudo: bool) -> list[str]:
    if not use_sudo or (hasattr(os, "geteuid") and os.geteuid() == 0) or not have("sudo"):
        return []
    if subprocess.run(["sudo", "-n", "true"], capture_output=True, check=False).returncode == 0:
        return ["sudo", "-n"]
    if sys.stdin.isatty() and subprocess.run(["sudo", "-v"], check=False).returncode == 0:
        return ["sudo", "-n"]
    eprint(f"{PROG}: sudo unavailable; privileged sections will be skipped")
    return []


def run_to_file(path: Path, argv: list[str]) -> None:
    try:
        with path.open("w") as handle:
            subprocess.run(argv, stdout=handle, stderr=subprocess.STDOUT, text=True, check=False)
    except OSError as exc:
        path.write_text(f"{argv[0]}: {exc}\n")


def collect(iface: str, sudo: list[str]) -> tuple[dict[str, str], list[tuple[str, Any]], dict[str, str]]:
    """Return metrics.env, ordered JSON items, and raw values for the summary."""
    env: dict[str, str] = {}
    items: list[tuple[str, Any]] = []

    def add_str(key: str, value: str | None) -> None:
        text = value or ""
        env[key] = text
        items.append((key, text))

    def add_num(key: str, value: str | None) -> None:
        text = str(value or "")
        number: int | float = to_number(text) if is_number(text) else 0
        env[key] = str(number)
        items.append((key, number))

    operstate = read_text(SYS_NET / iface / "operstate")
    speed = read_text(SYS_NET / iface / "speed")
    duplex = read_text(SYS_NET / iface / "duplex")
    mtu = read_text(SYS_NET / iface / "mtu")
    carrier_changes = read_text(SYS_NET / iface / "carrier_changes")

    rx_missed = ethtool_stat(iface, "rx_missed") or "0"
    softnet_dropped, softnet_tsq = softnet_totals()

    tcp_retrans = nstat_value("TcpRetransSegs") or "0"
    tcp_out_segs = nstat_value("TcpOutSegs") or "0"
    tcp_lost_retrans = nstat_value("TcpExtTCPLostRetransmit") or "0"
    tcp_timeouts = nstat_value("TcpExtTCPTimeouts") or "0"

    ring_rx = ethtool_current(iface, "-g", "RX") or "-1"
    ring_tx = ethtool_current(iface, "-g", "TX") or "-1"
    channels_combined = ethtool_current(iface, "-l", "Combined")
    channels_rx = ethtool_current(iface, "-l", "RX") or channels_combined or "-1"
    channels_tx = ethtool_current(iface, "-l", "TX") or channels_combined or "-1"

    pci = pci_address(iface)
    affinity = irq_affinity(iface)
    aspm = aspm_state(sudo, pci)
    gw = default_gw()
    ts_ip = capture(["tailscale", "ip", "-4"]).splitlines()
    tailscale_ip = ts_ip[0] if ts_ip else ""
    driver = ""
    driver_version = ""
    firmware = ""
    eee = ""
    if have("ethtool"):
        for line in capture(["ethtool", "-i", iface]).splitlines():
            if line.startswith("driver:"):
                driver = line.split(":", 1)[1].strip()
            elif line.startswith("version:"):
                driver_version = line.split(":", 1)[1].strip()
            elif line.startswith("firmware-version:"):
                firmware = line.split(":", 1)[1].strip()
        for line in capture(["ethtool", "--show-eee", iface]).splitlines():
            if "EEE status" in line:
                eee = line.split(": ", 1)[1] if ": " in line else ""
                break

    governor = read_text("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
    sysctl = {key: sysctl_value(key) for key in SYSCTL_KEYS}

    add_str("host", host_name())
    add_str("timestamp", datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
    add_str("kernel", capture(["uname", "-srm"]).strip())
    add_str("distro", distro_name())
    add_str("virt", capture(["systemd-detect-virt"]).strip())
    add_str("cpu", cpu_model())
    add_str("iface", iface)
    add_str("operstate", operstate)
    add_str("driver", driver)
    add_str("driver_version", driver_version)
    add_str("firmware", firmware)
    add_str("duplex", duplex)
    add_str("eee", eee)
    add_str("aspm", aspm)
    add_str("cpu_governor", governor)
    add_str("irq_affinity", affinity)
    add_str("default_gateway", gw)
    add_str("tailscale_ipv4", tailscale_ip)
    add_num("speed_mbps", speed)
    add_num("mtu", mtu)
    add_num("carrier_changes", carrier_changes)
    add_num("ring_rx", ring_rx)
    add_num("ring_tx", ring_tx)
    add_num("channels_rx", channels_rx)
    add_num("channels_tx", channels_tx)
    add_num("rx_bytes", stat_value(iface, "rx_bytes"))
    add_num("tx_bytes", stat_value(iface, "tx_bytes"))
    add_num("rx_packets", stat_value(iface, "rx_packets"))
    add_num("tx_packets", stat_value(iface, "tx_packets"))
    add_num("rx_errors", stat_value(iface, "rx_errors"))
    add_num("tx_errors", stat_value(iface, "tx_errors"))
    add_num("rx_dropped", stat_value(iface, "rx_dropped"))
    add_num("tx_dropped", stat_value(iface, "tx_dropped"))
    add_num("rx_missed", rx_missed)
    add_num("softnet_dropped", str(softnet_dropped))
    add_num("softnet_time_squeeze", str(softnet_tsq))
    add_num("tcp_retrans_segs", tcp_retrans)
    add_num("tcp_out_segs", tcp_out_segs)
    add_num("tcp_lost_retrans", tcp_lost_retrans)
    add_num("tcp_timeouts", tcp_timeouts)
    add_num("net_core_netdev_max_backlog", sysctl["net.core.netdev_max_backlog"])
    add_num("net_core_netdev_budget", sysctl["net.core.netdev_budget"])
    add_num("net_core_netdev_budget_usecs", sysctl["net.core.netdev_budget_usecs"])
    add_num("net_core_dev_weight", sysctl["net.core.dev_weight"])
    add_num("net_core_rmem_max", sysctl["net.core.rmem_max"])
    add_num("net_core_wmem_max", sysctl["net.core.wmem_max"])
    add_str("net_ipv4_tcp_congestion_control", sysctl["net.ipv4.tcp_congestion_control"])
    add_str("net_core_default_qdisc", sysctl["net.core.default_qdisc"])

    raw = {
        "host": env["host"],
        "iface": iface,
        "operstate": operstate,
        "driver": driver,
        "driver_version": driver_version,
        "firmware": firmware,
        "speed": speed,
        "duplex": duplex,
        "mtu": mtu,
        "eee": eee,
        "aspm": aspm,
        "ring_rx": ring_rx,
        "ring_tx": ring_tx,
        "channels_rx": channels_rx,
        "channels_tx": channels_tx,
        "carrier_changes": carrier_changes,
        "rx_bytes": env["rx_bytes"],
        "tx_bytes": env["tx_bytes"],
        "rx_errors": env["rx_errors"],
        "rx_dropped": env["rx_dropped"],
        "rx_missed": rx_missed,
        "softnet_dropped": str(softnet_dropped),
        "softnet_tsq": str(softnet_tsq),
        "tcp_retrans": tcp_retrans,
        "tcp_out_segs": tcp_out_segs,
        "gw": gw,
        "ts_ip": tailscale_ip,
        "affinity": affinity,
        "sysctl": sysctl,
    }
    return env, items, raw


def summary(raw: dict[str, str]) -> str:
    def or_question(value: str) -> str:
        return value or "?"

    def dash_negative(value: str) -> str:
        return "?" if value == "-1" else value

    sysctl = raw["sysctl"]
    return "\n".join(
        [
            f"host:            {raw['host']}",
            f"iface:           {raw['iface']} ({raw['operstate']})",
            f"driver:          {raw['driver'] or 'unknown'} {raw['driver_version']}",
            f"firmware:        {raw['firmware'] or 'unknown'}",
            (f"link:            {or_question(raw['speed'])} Mb/s "
             f"{or_question(raw['duplex'])}, mtu {raw['mtu']}"),
            f"eee/aspm:        {or_question(raw['eee'])} / {or_question(raw['aspm'])}",
            (f"ring/queues:     rx={dash_negative(raw['ring_rx'])} "
             f"tx={dash_negative(raw['ring_tx'])}, "
             f"rxq={dash_negative(raw['channels_rx'])} "
             f"txq={dash_negative(raw['channels_tx'])}"),
            f"carrier changes: {or_question(raw['carrier_changes'])}",
            f"rx/tx bytes:     {raw['rx_bytes']} / {raw['tx_bytes']}",
            f"rx errors/drops: {raw['rx_errors']} / {raw['rx_dropped']}",
            f"rx missed:       {raw['rx_missed']}",
            (f"softnet drops:   {raw['softnet_dropped']} "
             f"(time_squeeze {raw['softnet_tsq']})"),
            f"tcp retrans:     {raw['tcp_retrans']} / {raw['tcp_out_segs']} out segs",
            f"gateway:         {raw['gw'] or 'none'}",
            f"tailscale ipv4:  {raw['ts_ip'] or 'none'}",
            f"irq affinity:    {raw['affinity'] or 'unknown'}",
            (f"sysctl:          backlog={sysctl['net.core.netdev_max_backlog']} "
             f"budget={sysctl['net.core.netdev_budget']}/"
             f"{sysctl['net.core.netdev_budget_usecs']}us "
             f"dev_weight={sysctl['net.core.dev_weight']} "
             f"cc={sysctl['net.ipv4.tcp_congestion_control']} "
             f"qdisc={sysctl['net.core.default_qdisc']}"),
        ]
    ) + "\n"


def raw_commands(iface: str, pci: str) -> list[tuple[str, list[str]]]:
    commands = [
        ("ip-addr.txt", ["ip", "-d", "addr", "show"]),
        ("ip-route.txt", ["ip", "route", "show"]),
        ("ip-route6.txt", ["ip", "-6", "route", "show"]),
        ("ip-neigh.txt", ["ip", "neigh", "show"]),
        ("ip-link.txt", ["ip", "-d", "-s", "link", "show"]),
        ("ethtool-info.txt", ["ethtool", "-i", iface]),
        ("ethtool-stats.txt", ["ethtool", "-S", iface]),
        ("ethtool-ring.txt", ["ethtool", "-g", iface]),
        ("ethtool-channels.txt", ["ethtool", "-l", iface]),
        ("ethtool-features.txt", ["ethtool", "-k", iface]),
        ("ethtool-eee.txt", ["ethtool", "--show-eee", iface]),
        ("softnet_stat.txt", ["cat", "/proc/net/softnet_stat"]),
        ("nstat.txt", ["nstat", "-az"]),
        ("ss-summary.txt", ["ss", "-s"]),
        ("ss-listen.txt", ["ss", "-tulpn"]),
        ("qdisc.txt", ["tc", "-s", "qdisc", "show"]),
        ("resolv.conf.txt", ["cat", "/etc/resolv.conf"]),
        ("resolvectl.txt", ["resolvectl", "status"]),
        ("nmcli.txt", ["nmcli", "device", "status"]),
        ("networkctl.txt", ["networkctl", "status"]),
        ("systemctl-failed.txt", ["systemctl", "--failed", "--no-pager"]),
        ("dmesg.txt", ["dmesg"]),
        ("journal-kernel.txt", ["journalctl", "-k", "-b", "--no-pager", "-n", "200"]),
        ("iw.txt", ["iw", "dev"]),
        ("iw-link.txt", ["iw", "dev", iface, "link"]),
        ("tailscale-status.txt", ["tailscale", "status"]),
        ("tailscale-netcheck.txt", ["tailscale", "netcheck"]),
    ]
    if pci:
        commands.append(("lspci.txt", ["lspci", "-vv", "-s", pci]))
    return commands


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Collect a read-only snapshot of network state into a directory.\n"
            "Sudo is tried automatically for privileged sections; if it is\n"
            "unavailable or declined, the snapshot still runs without them."
        ),
        epilog=(
            "Environment:\n"
            "  NETDIAG_HOME    Base directory for outputs\n"
            "                  (default: ~/.local/state/netdiag)\n"
            "\n"
            "Output:\n"
            "  metrics.json, metrics.env, summary.txt, meta.txt and raw command output.\n"
            "  metrics.env is bash-sourceable; metrics.json is for net-report.py."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--iface", help="interface to inspect (default: default-route device)")
    parser.add_argument("--out", type=Path, help="output directory")
    parser.add_argument("--sudo", dest="want_sudo", action="store_true", default=True,
                        help="try sudo for privileged commands (default)")
    parser.add_argument("--no-sudo", dest="want_sudo", action="store_false",
                        help="never use sudo; run unprivileged")
    args = parser.parse_args(argv)

    iface = args.iface or default_dev()
    if not iface:
        die("could not determine a default-route interface; use --iface")
    if not (SYS_NET / iface).is_dir():
        die(f"no such interface: {iface}")

    base = Path(os.environ.get("NETDIAG_HOME") or Path.home() / ".local/state/netdiag")
    if args.out is None:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        args.out = base / "snapshots" / f"{Path(host_name_short())}-{stamp}"
    out = args.out
    out.mkdir(parents=True, exist_ok=True)

    sudo = sudo_prefix(args.want_sudo)
    env, items, raw = collect(iface, sudo)

    (out / "metrics.json").write_text(
        json.dumps(dict(items), indent=2, ensure_ascii=False) + "\n"
    )
    (out / "metrics.env").write_text(
        "".join(f"{key}={shlex.quote(value)}\n" for key, value in env.items())
    )

    (out / "meta.txt").write_text(
        "".join(
            f"{key}={value}\n"
            for key, value in [
                ("host", raw["host"]),
                ("timestamp", datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")),
                ("iface", iface),
                ("kernel", env["kernel"]),
                ("distro", env["distro"]),
                ("virt", env["virt"]),
                ("cpu", env["cpu"]),
                ("default_gateway", raw["gw"]),
            ]
        )
    )

    pci = pci_address(iface)
    for name, command in raw_commands(iface, pci):
        run_to_file(out / name, [*sudo, *command])

    (out / "summary.txt").write_text(summary(raw))
    print(f"snapshot: {out}")
    return 0


def host_name_short() -> str:
    name = capture(["hostname", "-s"]).strip()
    if not name:
        name = capture(["hostname"]).strip()
    return name


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
