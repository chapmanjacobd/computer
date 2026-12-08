#!/usr/bin/env python3
"""net-tune.py - evidence-based, driver-agnostic network tuning.

Discovers the interface, IRQ(s) and least-busy CPU, prints a plan, and only
changes anything with --apply. Changes are recorded in a JSON manifest that
--rollback can restore. Manifests written by the old shell version are still
accepted.

Only the Python standard library is used.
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
from typing import Any

PROG = "net-tune.py"
SYS_NET = Path("/sys/class/net")
PERSIST_SYSCTL_KEYS = (
    "net.core.netdev_max_backlog",
    "net.core.netdev_budget",
    "net.core.netdev_budget_usecs",
    "net.core.dev_weight",
    "net.ipv4.tcp_congestion_control",
)
AFFINITY_SCRIPT = Path("/usr/local/sbin/netdiag-irq-affinity.sh")
AFFINITY_SERVICE = Path("/etc/systemd/system/netdiag-irq-affinity.service")
SYSCTL_DROPIN = Path("/etc/sysctl.d/99-netdiag-tuning.conf")
MODULES_LOAD = Path("/etc/modules-load.d/tcp_bbr.conf")


def eprint(*args: object) -> None:
    print(*args, file=sys.stderr)


def die(message: str) -> None:
    eprint(f"{PROG}: {message}")
    raise SystemExit(1)


def have(command: str) -> bool:
    return shutil.which(command) is not None


def state_dir() -> Path:
    return Path(os.environ.get("NETDIAG_STATE", "/var/lib/netdiag"))


def sysctl_binary() -> str:
    return shutil.which("sysctl") or "/usr/sbin/sysctl"


def modprobe_binary() -> str:
    return shutil.which("modprobe") or "/usr/sbin/modprobe"


def capture(argv: list[str]) -> str:
    try:
        result = subprocess.run(argv, text=True, capture_output=True, check=False)
    except OSError:
        return ""
    return result.stdout


def run_checked(argv: list[str]) -> None:
    try:
        result = subprocess.run(argv, check=False)
    except OSError as exc:
        eprint(f"{PROG}: {exc}")
        raise SystemExit(127) from exc
    if result.returncode != 0:
        raise SystemExit(result.returncode)


def run_quiet(argv: list[str]) -> bool:
    try:
        return subprocess.run(
            argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        ).returncode == 0
    except OSError:
        return False


def sysctl_get(key: str) -> str:
    return capture([sysctl_binary(), "-n", key]).strip()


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


def host_short() -> str:
    name = capture(["hostname", "-s"]).strip()
    return name or capture(["hostname"]).strip()


def cpu_stats() -> list[tuple[str, int, int]]:
    stats: list[tuple[str, int, int]] = []
    try:
        lines = Path("/proc/stat").read_text(errors="replace").splitlines()
    except OSError:
        return stats
    for line in lines:
        fields = line.split()
        if len(fields) < 9 or not re.fullmatch(r"cpu[0-9]+", fields[0]):
            continue
        values = [int(field) for field in fields[1:]]
        total = sum(values[0:8])
        idle = values[3] + values[4]
        stats.append((fields[0], total, idle))
    return stats


def pick_cpu() -> tuple[str, int]:
    before = {name: (total, idle) for name, total, idle in cpu_stats()}
    time.sleep(1)
    best = ""
    best_busy = 101
    for name, total, idle in cpu_stats():
        if name not in before:
            continue
        total0, idle0 = before[name]
        delta_total = total - total0
        delta_idle = idle - idle0
        if delta_total <= 0:
            continue
        busy = (delta_total - delta_idle) * 100 // delta_total
        if busy < best_busy:
            best_busy = busy
            best = name.removeprefix("cpu")
    return best, best_busy


def irqs_for(iface: str) -> list[str]:
    try:
        lines = Path("/proc/interrupts").read_text(errors="replace").splitlines()
    except OSError:
        return []
    irqs: list[str] = []
    for line in lines:
        if iface in line:
            fields = line.split()
            if fields:
                irqs.append(fields[0].rstrip(":"))
    return irqs


def maybe_reexec_root(apply: bool, rollback: str, argv: list[str]) -> None:
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return
    if not apply and not rollback:
        return
    if not have("sudo"):
        return
    self_path = str(Path(sys.argv[0]).resolve())
    if run_quiet(["sudo", "-n", "true"]):
        os.execvp("sudo", ["sudo", "-n", "--", self_path, *argv])
    if sys.stdin.isatty() and run_quiet(["sudo", "-v"]):
        os.execvp("sudo", ["sudo", "-n", "--", self_path, *argv])


def require_root() -> None:
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        die("run with sudo for --apply/--rollback")


def load_manifest(path: Path) -> dict[str, Any]:
    text = path.read_text(errors="replace")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return load_legacy_manifest(path)
    if not isinstance(data, dict) or "old_sys" not in data:
        die(f"manifest has no old_sys array: {path}")
    return data


def load_legacy_manifest(path: Path) -> dict[str, Any]:
    """Read a manifest written by the old shell implementation."""
    script = r'''
source "$1" || exit 1
for name in OLD_SYS NEW_SYS OLD_IRQ NEW_IRQ CREATED_FILES; do
    eval "items=(\"\${${name}[@]:-}\")"
    for item in "${items[@]}"; do
        printf '%s\t%s\n' "$name" "$item"
    done
done
for item in "${EXISTING_FILES[@]:-}"; do
    printf 'EXISTING_FILES\t%s\n' "$item"
done
'''
    result = subprocess.run(
        ["bash", "-c", script, "_", str(path)], text=True, capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        die(f"cannot read legacy manifest: {path}")
    manifest: dict[str, Any] = {
        "old_sys": [], "new_sys": [], "old_irq": [], "new_irq": [],
        "created_files": [], "existing_files": [],
    }
    key_map = {
        "OLD_SYS": "old_sys", "NEW_SYS": "new_sys", "OLD_IRQ": "old_irq",
        "NEW_IRQ": "new_irq", "CREATED_FILES": "created_files",
        "EXISTING_FILES": "existing_files",
    }
    for line in result.stdout.splitlines():
        name, _, value = line.partition("\t")
        if not value:
            continue
        target = key_map.get(name)
        if target is None:
            continue
        if target == "existing_files":
            path_value, _, backup = value.partition("|")
            manifest[target].append({"path": path_value, "backup": backup})
        else:
            manifest[target].append(value)
    return manifest


def emit_plan(iface: str, irqs: list[str], cpu: str, cpu_busy: int,
              old_sys: list[str], new_sys: list[str],
              old_irq: list[str], new_irq: list[str],
              current_cc: str) -> None:
    proposed_bbr = any(
        item.startswith("net.ipv4.tcp_congestion_control=bbr") for item in new_sys
    )
    congestion = "bbr" if proposed_bbr else (current_cc or "?")
    print(f"interface:   {iface}")
    print(f"irqs:        {' '.join(irqs) if irqs else 'none found'}")
    busy = "?" if cpu_busy < 0 else str(cpu_busy)
    print(f"target cpu:  {cpu} (busy {busy}%)")
    print(f"congestion:  {current_cc or '?'} -> {congestion}")

    if not old_sys and not old_irq:
        print()
        print("No changes suggested.")
        return

    print()
    print("Plan:")
    for old, new in zip(old_sys, new_sys):
        key, _, value = old.partition("=")
        print(f"  sysctl {key}: {value} -> {new.partition('=')[2]}")
    for old, new in zip(old_irq, new_irq):
        irq, _, value = old.partition("=")
        print(f"  irq {irq} affinity: {value} -> {new.partition('=')[2]}")


def apply(iface: str, cpu: str, persist: bool,
          old_sys: list[str], new_sys: list[str],
          old_irq: list[str], new_irq: list[str]) -> int:
    require_root()
    directory = state_dir()
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    host = host_short()
    manifest_path = directory / f"tune-{host}-{stamp}.json"
    backup_dir = directory / f"tune-{host}-{stamp}.files"
    backup_dir.mkdir(parents=True, exist_ok=True)

    created_files: list[str] = []
    existing_files: list[dict[str, str]] = []
    persist_files: list[Path] = []
    if persist:
        persist_files.append(SYSCTL_DROPIN)
        if any(item.startswith("net.ipv4.tcp_congestion_control=bbr")
               for item in new_sys) or \
                sysctl_get("net.ipv4.tcp_congestion_control") == "bbr":
            persist_files.append(MODULES_LOAD)
        if new_irq:
            persist_files.extend([AFFINITY_SCRIPT, AFFINITY_SERVICE])

        for path in persist_files:
            if path.exists():
                backup = backup_dir / str(path).replace("/", "_")
                shutil.copy2(path, backup)
                existing_files.append({"path": str(path), "backup": str(backup)})
            else:
                created_files.append(str(path))

    manifest = {
        "prog": PROG,
        "timestamp": stamp,
        "iface": iface,
        "cpu": cpu,
        "old_sys": old_sys,
        "new_sys": new_sys,
        "old_irq": old_irq,
        "new_irq": new_irq,
        "created_files": created_files,
        "existing_files": existing_files,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    manifest_path.chmod(0o600)

    print()
    print("Applying...")
    if any(item.startswith("net.ipv4.tcp_congestion_control=bbr") for item in new_sys):
        run_quiet([modprobe_binary(), "tcp_bbr"])
    for pair in new_sys:
        key, _, value = pair.partition("=")
        run_checked([sysctl_binary(), "-w", f"{key}={value}"])
    for pair in new_irq:
        irq, _, value = pair.partition("=")
        irq_path = Path(f"/proc/irq/{irq}/smp_affinity_list")
        try:
            irq_path.write_text(value + "\n")
        except OSError:
            pass

    if persist:
        write_persist_files(iface, cpu, new_irq, manifest_path)
        run_quiet(["systemctl", "daemon-reload"])
        run_quiet([sysctl_binary(), "--system"])

    print(f"manifest: {manifest_path}")
    print(f"rollback: sudo {PROG} --rollback {manifest_path}")
    return 0


def write_persist_files(iface: str, cpu: str, new_irq: list[str],
                        manifest_path: Path) -> None:
    lines = [
        f"# Generated by {PROG} on {datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}",
        f"# Roll back with: sudo {PROG} --rollback {manifest_path}",
    ]
    for key in PERSIST_SYSCTL_KEYS:
        value = sysctl_get(key)
        if value:
            lines.append(f"{key} = {value}")
    SYSCTL_DROPIN.write_text("\n".join(lines) + "\n")

    if sysctl_get("net.ipv4.tcp_congestion_control") == "bbr":
        MODULES_LOAD.write_text("tcp_bbr\n")

    if new_irq:
        AFFINITY_SCRIPT.write_text(
            "#!/bin/sh\n"
            f"IFACE=${{IFACE:-{iface}}}\n"
            f"CPU=${{CPU:-{cpu}}}\n"
            "for irq in $(awk -v i=\"$IFACE\" '$0 ~ i {sub(\":\", \"\", $1); print $1}' "
            "/proc/interrupts); do\n"
            "    [ -d \"/proc/irq/$irq\" ] && "
            "printf '%s\\n' \"$CPU\" >\"/proc/irq/$irq/smp_affinity_list\"\n"
            "done\n"
        )
        AFFINITY_SCRIPT.chmod(0o755)
        AFFINITY_SERVICE.write_text(
            "[Unit]\n"
            "Description=Pin NIC IRQ to a dedicated CPU\n"
            "After=network.target\n"
            "\n"
            "[Service]\n"
            "Type=oneshot\n"
            f"ExecStart={AFFINITY_SCRIPT}\n"
            "RemainAfterExit=yes\n"
            "\n"
            "[Install]\n"
            "WantedBy=multi-user.target\n"
        )
        run_quiet(["systemctl", "daemon-reload"])
        run_quiet(["systemctl", "enable", "--now", "netdiag-irq-affinity.service"])


def rollback(path: Path) -> int:
    require_root()
    if not path.is_file():
        die(f"cannot read manifest: {path}")
    manifest = load_manifest(path)

    for pair in manifest.get("old_sys", []):
        key, _, value = pair.partition("=")
        if key:
            run_checked([sysctl_binary(), "-w", f"{key}={value}"])

    for pair in manifest.get("old_irq", []):
        irq, _, value = pair.partition("=")
        irq_path = Path(f"/proc/irq/{irq}/smp_affinity_list")
        if irq_path.parent.is_dir():
            try:
                irq_path.write_text(value + "\n")
            except OSError:
                pass

    created = [str(item) for item in manifest.get("created_files", [])]
    if any(item.endswith("netdiag-irq-affinity.service") for item in created):
        run_quiet(["systemctl", "disable", "--now", "netdiag-irq-affinity.service"])
    for item in created:
        try:
            Path(item).unlink()
        except OSError:
            pass

    for entry in manifest.get("existing_files", []):
        backup = Path(str(entry.get("backup", "")))
        target = Path(str(entry.get("path", "")))
        if backup.is_file() and target:
            try:
                shutil.copy2(backup, target)
            except OSError:
                pass

    run_quiet(["systemctl", "daemon-reload"])
    run_quiet([sysctl_binary(), "--system"])
    print(f"rolled back: {path}")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Suggest (and optionally apply) generic network tuning:\n"
            "  - net.core.netdev_max_backlog / netdev_budget / netdev_budget_usecs\n"
            "  - net.core.dev_weight\n"
            "  - net.ipv4.tcp_congestion_control=bbr when available\n"
            "  - NIC IRQ affinity to the least-busy CPU"
        ),
        epilog=(
            "--apply and --rollback re-exec with sudo automatically when possible.\n"
            "\n"
            "Environment:\n"
            "  NETDIAG_STATE     Manifest directory (default: /var/lib/netdiag)\n"
            "\n"
            "Examples:\n"
            "  sudo net-tune.py\n"
            "  sudo net-tune.py --apply\n"
            "  sudo net-tune.py --apply --persist\n"
            "  sudo net-tune.py --rollback /var/lib/netdiag/tune-host-20261203T170000Z.json"
            "/var/lib/netdiag/tune-host-20261203T170000Z.json"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--iface", help="interface to tune (default: default-route device)")
    parser.add_argument("--cpu", help="target CPU for the NIC IRQ (default: least busy)")
    parser.add_argument("--apply", action="store_true",
                        help="apply the plan (default is dry-run)")
    parser.add_argument("--persist", action="store_true",
                        help="also write sysctl.d/modules-load.d and a systemd service")
    parser.add_argument("--rollback", type=Path, metavar="FILE",
                        help="restore a previous manifest")
    args = parser.parse_args(argv)

    maybe_reexec_root(args.apply, str(args.rollback or ""), argv)

    if args.rollback is not None:
        return rollback(args.rollback)

    if args.persist and not args.apply:
        die("--persist requires --apply")

    iface = args.iface or default_dev()
    if not iface:
        die("could not determine a default-route interface; use --iface")
    if not (SYS_NET / iface).is_dir():
        die(f"no such interface: {iface}")

    irqs = irqs_for(iface)
    if args.cpu:
        cpu = args.cpu
        cpu_busy = -1
    else:
        cpu, cpu_busy = pick_cpu()
    if not cpu:
        die("could not determine a target CPU; use --cpu")
    if not re.fullmatch(r"[0-9]+", cpu):
        die("cpu must be an integer")
    try:
        cpu_count = len(os.sched_getaffinity(0))
    except AttributeError:
        cpu_count = os.cpu_count() or 0
    if int(cpu) >= cpu_count:
        die(f"cpu {cpu} is out of range (0..{cpu_count - 1})")

    old_sys: list[str] = []
    new_sys: list[str] = []
    old_irq: list[str] = []
    new_irq: list[str] = []

    def add_sys_change(key: str, new: str) -> None:
        current = sysctl_get(key)
        if current and current == new:
            return
        old_sys.append(f"{key}={current}")
        new_sys.append(f"{key}={new}")

    backlog = sysctl_get("net.core.netdev_max_backlog")
    if backlog.isdigit() and int(backlog) < 4096:
        add_sys_change("net.core.netdev_max_backlog", "16384")

    budget = sysctl_get("net.core.netdev_budget")
    if budget.isdigit() and int(budget) < 600:
        add_sys_change("net.core.netdev_budget", "1200")

    budget_usecs = sysctl_get("net.core.netdev_budget_usecs")
    if budget_usecs.isdigit() and int(budget_usecs) < 4000:
        add_sys_change("net.core.netdev_budget_usecs", "8000")

    dev_weight = sysctl_get("net.core.dev_weight")
    if dev_weight.isdigit() and int(dev_weight) < 128:
        add_sys_change("net.core.dev_weight", "128")

    cc = sysctl_get("net.ipv4.tcp_congestion_control")
    available = sysctl_get("net.ipv4.tcp_available_congestion_control")
    if cc != "bbr" and (
        "bbr" in available or run_quiet([modprobe_binary(), "-n", "tcp_bbr"])
    ):
        add_sys_change("net.ipv4.tcp_congestion_control", "bbr")

    for irq in irqs:
        affinity_path = Path(f"/proc/irq/{irq}/smp_affinity_list")
        try:
            current = affinity_path.read_text().strip()
        except OSError:
            continue
        if not current or current == cpu:
            continue
        old_irq.append(f"{irq}={current}")
        new_irq.append(f"{irq}={cpu}")

    propose_only = not old_sys and not old_irq
    emit_plan(iface, irqs, cpu, cpu_busy, old_sys, new_sys, old_irq, new_irq, cc)
    if propose_only:
        return 0
    if not args.apply:
        print()
        print("Dry run. Re-run with --apply to change these values.")
        return 0

    return apply(iface, cpu, args.persist, old_sys, new_sys, old_irq, new_irq)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
