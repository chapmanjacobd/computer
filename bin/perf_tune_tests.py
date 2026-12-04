#!/usr/bin/env python3
"""Tests for perf.tune."""

from __future__ import annotations

import dataclasses
import doctest
import json
import runpy
import types
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).with_name("perf.tune")
MODULE = types.ModuleType("perf_tune")
MODULE.__dict__.update(runpy.run_path(str(MODULE_PATH)))
lt = MODULE


@pytest.fixture
def snapshot():
    """Build a Snapshot with only the fields a test cares about."""

    def make(**overrides: object) -> object:
        return lt.Snapshot(**overrides)

    return make


def test_doctests() -> None:
    results = doctest.testmod(MODULE, verbose=False)
    assert results.failed == 0


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("always [madvise] never", "madvise"),
        ("none", "none"),
        ("", ""),
    ],
)
def test_bracket_value(text: str, expected: str) -> None:
    assert lt.bracket_value(text) == expected


def test_parse_psi() -> None:
    parsed = lt.parse_psi(
        "some avg10=12.50 avg60=3.00 avg300=1.00 total=42\nfull avg10=0.00 total=0\n"
    )
    assert parsed["some"]["avg10"] == pytest.approx(12.5)
    assert parsed["full"]["avg10"] == pytest.approx(0.0)


def test_parse_meminfo() -> None:
    parsed = lt.parse_meminfo("MemTotal:       32768 kB\nMemAvailable:    8192 kB\n")
    assert parsed == {"MemTotal": 32768, "MemAvailable": 8192}


def test_parse_interrupts() -> None:
    text = " 126: 1 2 3 4 xhci_hcd\n 134: 5 6 7 8 IR-PCI nvme0q1\n LOC: 9 9 9 9\n"
    assert lt.parse_interrupts(text) == {"xhci_hcd": 10, "nvme0q1": 26}


def test_collect_vm_sysctls_preserves_zero(tmp_path: Path) -> None:
    (tmp_path / "swappiness").write_text("0\n")
    (tmp_path / "page-cluster").write_text("0\n")

    sysctls = lt.collect_vm_sysctls(tmp_path)

    assert sysctls["swappiness"] == 0
    assert sysctls["page-cluster"] == 0


def test_collect_vm_sysctls_uses_defaults_when_missing(tmp_path: Path) -> None:
    assert lt.collect_vm_sysctls(tmp_path) == {
        "swappiness": 60,
        "dirty_bytes": 0,
        "dirty_background_bytes": 0,
        "page-cluster": 3,
        "max_map_count": 0,
    }


def test_diff_counters() -> None:
    before = lt.Counters(
        timestamp=10.0,
        cpu_total=1000,
        cpu_idle=500,
        ctxt=100,
        disks={"nvme0n1": (10, 100, 20, 200)},
        net_rx=0,
        net_tx=0,
        irqs={"xhci_hcd": 100},
    )
    after = lt.Counters(
        timestamp=11.0,
        cpu_total=2000,
        cpu_idle=600,
        ctxt=1100,
        disks={"nvme0n1": (30, 300, 40, 600)},
        net_rx=1_048_576,
        net_tx=2_097_152,
        irqs={"xhci_hcd": 300},
    )
    sample = lt.diff_counters(before, after)
    assert sample.seconds == pytest.approx(1.0)
    assert sample.cpu_busy_pct == pytest.approx(90.0)
    assert sample.ctxt_per_s == pytest.approx(1000.0)
    assert sample.disk_read_mib_s == pytest.approx(200 * 512 / 1048576)
    assert sample.disk_write_mib_s == pytest.approx(400 * 512 / 1048576)
    assert sample.iops == pytest.approx(40.0)
    assert sample.net_rx_mib_s == pytest.approx(1.0)
    assert sample.net_tx_mib_s == pytest.approx(2.0)
    assert sample.irq_rates == (("xhci_hcd", pytest.approx(200.0)),)


def test_evaluate_load_flags_saturation(snapshot) -> None:
    findings = lt.evaluate_load(
        snapshot(ncpu=4, load1=12.0, cpu_busy_pct=99.0, psi_cpu_some=65.0)
    )
    by_key = {finding.key: finding for finding in findings}
    assert by_key["cpu-saturated"].status == "crit"
    assert "CPU is saturated" in by_key["cpu-saturated"].title


def test_evaluate_load_quiet_when_idle(snapshot) -> None:
    findings = lt.evaluate_load(
        snapshot(ncpu=8, load1=0.2, cpu_busy_pct=4.0, psi_cpu_some=0.0)
    )
    by_key = {finding.key: finding for finding in findings}
    assert by_key["cpu-busy"].status == "ok"


def test_evaluate_memory_flags_oom(snapshot) -> None:
    findings = lt.evaluate_memory(
        snapshot(
            mem_total_kib=32 * 1024 * 1024,
            mem_available_kib=1024 * 1024,
            swap_total_kib=16 * 1024 * 1024,
            swap_free_kib=1024,
            psi_mem_some=30.0,
            psi_mem_full=8.0,
            oom_count=2,
            oom_victims=("ffmpeg", "ffmpeg"),
        )
    )
    finding = findings[0]
    assert finding.key == "memory-pressure"
    assert finding.status == "crit"
    assert "ffmpeg" in finding.detail


def test_usb_auto_creates_runtime_and_udev(snapshot) -> None:
    device = lt.UsbInput(
        name="USB Receiver",
        vendor="046d",
        product="c52b",
        control="auto",
        delay_ms=2000,
        sysfs="/sys/bus/usb/devices/1-4.3",
    )
    findings = lt.evaluate_usb(snapshot(usb_inputs=(device,)))
    by_key = {finding.key: finding for finding in findings}
    finding = by_key["usb-input-power"]
    assert finding.status == "warn"
    assert finding.writes == (
        lt.Write("/sys/bus/usb/devices/1-4.3/power/control", "on"),
    )
    assert any('ATTR{idVendor}=="046d"' in rule for rule in finding.udev)


def test_usb_reconnect_is_warning(snapshot) -> None:
    findings = lt.evaluate_usb(
        snapshot(usb_inputs=(), usb_reconnects=(("Compx 2.4G Receiver Mouse", 3),))
    )
    by_key = {finding.key: finding for finding in findings}
    assert by_key["usb-reconnect"].status == "warn"
    assert "x3" in by_key["usb-reconnect"].detail


def test_epp_tune_writes_each_cpu(snapshot) -> None:
    findings = lt.evaluate_cpu(
        snapshot(
            intel_pstate=True,
            governors=(("powersave", 2),),
            epps=((0, "power"), (1, "balance_power")),
        )
    )
    by_key = {finding.key: finding for finding in findings}
    finding = by_key["cpu-epp"]
    assert finding.apply_by_default is True
    paths = {write.path for write in finding.writes}
    assert "/sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference" in paths
    assert "/sys/devices/system/cpu/cpu1/cpufreq/energy_performance_preference" in paths
    assert finding.service


def test_deep_cstate_is_aggressive(snapshot) -> None:
    states = (
        lt.CpuIdleState(index=0, name="POLL", latency_us=0, disabled=False),
        lt.CpuIdleState(index=3, name="C3_ACPI", latency_us=1048, disabled=False),
    )
    findings = lt.evaluate_cpu(snapshot(ncpu=2, cpuidle=states))
    by_key = {finding.key: finding for finding in findings}
    assert by_key["cpu-cstates"].apply_by_default is False
    assert len(by_key["cpu-cstates"].writes) == 2


def test_ssd_scheduler_suggests_none(snapshot) -> None:
    devices = (
        lt.BlockDevice(name="nvme0n1", rotational=False, scheduler="mq-deadline"),
        lt.BlockDevice(name="sda", rotational=True, scheduler="bfq"),
    )
    findings = lt.evaluate_storage(snapshot(block_devices=devices))
    by_key = {finding.key: finding for finding in findings}
    finding = by_key["block-scheduler-ssd"]
    assert finding.writes == (lt.Write("/sys/block/nvme0n1/queue/scheduler", "none"),)
    assert finding.apply_by_default is True


def test_hdd_scheduler_is_aggressive(snapshot) -> None:
    devices = (lt.BlockDevice(name="sda", rotational=True, scheduler="mq-deadline"),)
    findings = lt.evaluate_storage(snapshot(block_devices=devices))
    by_key = {finding.key: finding for finding in findings}
    assert by_key["block-scheduler-hdd"].apply_by_default is False


def test_selected_findings_respects_aggressive(snapshot) -> None:
    findings = lt.evaluate_cpu(
        snapshot(
            intel_pstate=True,
            governors=(("powersave", 1),),
            epps=((0, "power"),),
            cpuidle=(
                lt.CpuIdleState(index=3, name="C3", latency_us=5000, disabled=False),
            ),
        )
    )
    safe_keys = {
        finding.key for finding in lt.selected_findings(findings, aggressive=False)
    }
    all_keys = {
        finding.key for finding in lt.selected_findings(findings, aggressive=True)
    }
    assert "cpu-epp" in safe_keys
    assert "cpu-cstates" not in safe_keys
    assert "cpu-cstates" in all_keys


def test_balanced_skips_cstates_and_hdd_bfq(snapshot) -> None:
    states = (lt.CpuIdleState(index=3, name="C3", latency_us=5000, disabled=False),)
    cpu_findings = lt.evaluate_cpu(snapshot(ncpu=2, cpuidle=states), "balanced")
    assert "cpu-cstates" not in {finding.key for finding in cpu_findings}

    devices = (lt.BlockDevice(name="sda", rotational=True, scheduler="mq-deadline"),)
    storage_findings = lt.evaluate_storage(snapshot(block_devices=devices), "balanced")
    assert "block-scheduler-hdd" not in {finding.key for finding in storage_findings}


def test_latency_hdd_targets_bfq(snapshot) -> None:
    devices = (lt.BlockDevice(name="sda", rotational=True, scheduler="mq-deadline"),)
    findings = lt.evaluate_storage(snapshot(block_devices=devices), "latency")
    finding = {entry.key: entry for entry in findings}["block-scheduler-hdd"]
    assert finding.target == "bfq"
    assert finding.apply_by_default is False
    assert finding.writes == (lt.Write("/sys/block/sda/queue/scheduler", "bfq"),)


def test_throughput_hdd_targets_mq_deadline(snapshot) -> None:
    devices = (lt.BlockDevice(name="sda", rotational=True, scheduler="bfq"),)
    findings = lt.evaluate_storage(snapshot(block_devices=devices), "throughput")
    finding = {entry.key: entry for entry in findings}["block-scheduler-hdd"]
    assert finding.target == "mq-deadline"
    assert finding.apply_by_default is True
    assert finding.writes == (
        lt.Write("/sys/block/sda/queue/scheduler", "mq-deadline"),
    )
    assert 'ATTR{queue/scheduler}="mq-deadline"' in finding.udev[0]


def test_throughput_epp_and_governor_target_performance(snapshot) -> None:
    data = snapshot(
        ncpu=2,
        intel_pstate=True,
        governors=(("powersave", 2),),
        epps=((0, "balance_performance"), (1, "balance_performance")),
    )
    findings = lt.evaluate_cpu(data, "throughput")
    by_key = {finding.key: finding for finding in findings}
    assert by_key["cpu-epp"].target == "performance"
    assert all(write.value == "performance" for write in by_key["cpu-epp"].writes)
    assert by_key["cpu-governor"].target == "performance"
    assert len(by_key["cpu-governor"].writes) == 2


def test_throughput_skips_latency_only_tweaks(snapshot) -> None:
    data = snapshot(
        ncpu=2,
        dirty_bytes=2 * 1024**3,
        zram_disksize=16 * 1024**3,
        page_cluster=3,
        thp="always",
        cpuidle=(lt.CpuIdleState(index=3, name="C3", latency_us=5000, disabled=False),),
    )
    storage = lt.evaluate_storage(data, "throughput")
    storage_keys = {finding.key for finding in storage}
    assert "dirty-writeback" not in storage_keys
    assert "zram-page-cluster" not in storage_keys
    assert "thp" not in storage_keys

    cpu = lt.evaluate_cpu(data, "throughput")
    assert "cpu-cstates" not in {finding.key for finding in cpu}


def test_throughput_readahead(snapshot) -> None:
    devices = (
        lt.BlockDevice(
            name="sda", rotational=True, scheduler="mq-deadline", read_ahead_kb=1024
        ),
    )
    findings = lt.evaluate_storage(snapshot(block_devices=devices), "throughput")
    finding = {entry.key: entry for entry in findings}["block-readahead"]
    assert finding.target == "4096 KiB"
    assert finding.writes == (lt.Write("/sys/block/sda/queue/read_ahead_kb", "4096"),)


def test_format_report_shows_profile(snapshot) -> None:
    report = lt.format_report(snapshot(host="test"), [], "throughput")
    assert "profile  throughput" in report


def test_report_dict_includes_profile(snapshot) -> None:
    payload = lt.report_as_dict(snapshot(), [], profile="balanced")
    assert payload["profile"] == "balanced"


def test_parse_args_profile() -> None:
    args = lt.parse_args(["--profile", "throughput"])
    assert args.profile == "throughput"


def test_collect_cpuidle_parses_state_index(tmp_path: Path) -> None:
    state = tmp_path / "devices" / "system" / "cpu" / "cpu0" / "cpuidle" / "state3"
    state.mkdir(parents=True)
    (state / "name").write_text("C3\n")
    (state / "latency").write_text("1048\n")
    (state / "disable").write_text("0\n")

    assert lt.collect_cpuidle(tmp_path) == (
        lt.CpuIdleState(index=3, name="C3", latency_us=1048, disabled=False),
    )


def test_tuned_verify_failure_is_a_warning(snapshot) -> None:
    findings = lt.evaluate_general(
        snapshot(tuned_profile="throughput-performance", tuned_verified=False)
    )
    by_key = {finding.key: finding for finding in findings}
    assert by_key["tuned-profile"].status == "warn"
    assert "verification failed" in by_key["tuned-profile"].current


def test_build_sysctl_conf() -> None:
    findings = [
        lt.Finding(
            key="x",
            title="x",
            status="info",
            detail="x",
            sysctl=(("vm.page-cluster", "0"),),
        )
    ]
    content = lt.build_sysctl_conf(findings)
    assert lt.MANAGED_MARKER in content
    assert "vm.page-cluster = 0" in content


def test_build_service_unit() -> None:
    findings = [
        lt.Finding(
            key="x",
            title="x",
            status="info",
            detail="x",
            service=("echo 1 > /sys/example",),
        )
    ]
    content = lt.build_service_unit(findings)
    assert "ExecStart=/bin/sh -c 'echo 1 > /sys/example'" in content
    assert "WantedBy=multi-user.target" in content


def test_write_managed_refuses_foreign_file(tmp_path: Path) -> None:
    path = tmp_path / "conf"
    path.write_text("hand written\n")
    with pytest.raises(ValueError):
        lt.write_managed(path, f"# {lt.MANAGED_MARKER}\nnew\n")


def test_write_managed_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "conf"
    content = f"# {lt.MANAGED_MARKER}\nvalue = 1\n"
    assert lt.write_managed(path, content) == "wrote"
    assert lt.write_managed(path, content) == "unchanged"


def test_apply_runtime_writes_when_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "value"
    target.write_text("old\n")
    monkeypatch.setattr(lt.os, "geteuid", lambda: 0)
    results = lt.apply_runtime([lt.Write(str(target), "42")], execute=True)
    assert results[0].action == "applied"
    assert target.read_text() == "42\n"


def test_apply_runtime_reports_permission_without_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "value"
    target.write_text("old\n")
    monkeypatch.setattr(lt.os, "geteuid", lambda: 1000)
    results = lt.apply_runtime([lt.Write(str(target), "42")], execute=True)
    assert results[0].action == "denied"
    assert target.read_text() == "old\n"


def test_apply_permanent_removes_stale_managed_file(tmp_path: Path) -> None:
    path = tmp_path / "sysctl.d" / lt.SYSCTL_CONF
    lt.write_managed(path, f"# {lt.MANAGED_MARKER}\nvm.page-cluster = 0\n")
    assert path.exists()
    lt.apply_permanent([], tmp_path)
    assert not path.exists()


def test_apply_permanent_links_service_unit(tmp_path: Path) -> None:
    findings = [
        lt.Finding(
            key="x",
            title="x",
            status="info",
            detail="x",
            service=("echo 1 > /sys/example",),
        )
    ]
    lt.apply_permanent(findings, tmp_path)
    wants = (
        tmp_path / "systemd" / "system" / "multi-user.target.wants" / lt.SERVICE_UNIT
    )
    assert wants.is_symlink()


def test_plan_permanent_create_update_and_diff(tmp_path: Path) -> None:
    finding = lt.Finding(
        key="x",
        title="x",
        status="info",
        detail="x",
        sysctl=(("vm.page-cluster", "0"),),
    )
    path = tmp_path / "sysctl.d" / lt.SYSCTL_CONF

    plan = lt.plan_permanent([finding], tmp_path)
    item = {entry.path: entry for entry in plan}[path]
    assert item.action == "create"
    assert "--- /dev/null" in item.diff
    assert "+vm.page-cluster = 0" in item.diff

    lt.apply_plan(plan, tmp_path)
    assert path.exists()

    unchanged = {entry.path: entry for entry in lt.plan_permanent([finding], tmp_path)}[
        path
    ]
    assert unchanged.action == "unchanged"

    finding2 = dataclasses.replace(
        finding,
        sysctl=(("vm.page-cluster", "0"), ("fs.inotify.max_user_watches", "524288")),
    )
    update = {entry.path: entry for entry in lt.plan_permanent([finding2], tmp_path)}[
        path
    ]
    assert update.action == "update"
    assert "-vm.page-cluster = 0" not in update.diff
    assert "+fs.inotify.max_user_watches = 524288" in update.diff


def test_plan_permanent_conflict_is_not_written(tmp_path: Path) -> None:
    path = tmp_path / "sysctl.d" / lt.SYSCTL_CONF
    path.parent.mkdir(parents=True)
    path.write_text("hand written\n")
    finding = lt.Finding(
        key="x",
        title="x",
        status="info",
        detail="x",
        sysctl=(("vm.page-cluster", "0"),),
    )

    plan = lt.plan_permanent([finding], tmp_path)
    item = {entry.path: entry for entry in plan}[path]
    assert item.action == "conflict"
    assert "-hand written" in item.diff

    results = lt.apply_plan(plan, tmp_path)
    assert (path, "conflict") in results
    assert path.read_text() == "hand written\n"


def test_format_permanent_plan_includes_diff(tmp_path: Path) -> None:
    finding = lt.Finding(
        key="x",
        title="x",
        status="info",
        detail="x",
        sysctl=(("vm.page-cluster", "0"),),
    )
    plan = lt.plan_permanent([finding], tmp_path)
    text = lt.format_permanent_plan(plan)
    assert f"+ {tmp_path / 'sysctl.d' / lt.SYSCTL_CONF}" in text
    assert "--- /dev/null" in text
    assert "+++ " in text
    assert "1 create" in text


def test_scan_rpm_conflicts(tmp_path: Path) -> None:
    base = tmp_path / "sysctl.d" / "99-example.conf"
    base.parent.mkdir(parents=True)
    base.write_text("old = 1\n")
    sibling = base.with_name(base.name + ".rpmnew")
    sibling.write_text("old = 2\n")

    conflicts = lt.scan_rpm_conflicts(tmp_path)
    assert len(conflicts) == 1
    assert conflicts[0].kind == "rpmnew"
    assert "-old = 1" in conflicts[0].diff
    assert "+old = 2" in conflicts[0].diff

    text = lt.format_rpm_conflicts(conflicts)
    assert "rpmconf" in text
    assert str(sibling) in text


def test_scan_rpm_conflicts_ignores_other_files(tmp_path: Path) -> None:
    (tmp_path / "sysctl.d").mkdir()
    (tmp_path / "sysctl.d" / "normal.conf").write_text("x = 1\n")
    assert lt.scan_rpm_conflicts(tmp_path) == ()


def test_report_splits_normal_and_aggressive(snapshot) -> None:
    data = snapshot(
        ncpu=1,
        intel_pstate=True,
        governors=(("powersave", 1),),
        epps=((0, "power"),),
        cpuidle=(lt.CpuIdleState(index=3, name="C3", latency_us=5000, disabled=False),),
    )
    report = lt.format_report(data, lt.evaluate(data))
    normal, aggressive = report.split(
        "Aggressive tuning opportunities (--aggressive)", 1
    )
    normal_list = normal.split("Tuning opportunities", 1)[1]
    assert "cpu-epp" in normal_list
    assert "cpu-cstates" not in normal_list
    assert "cpu-cstates" in aggressive


def test_format_apply_results_marks_dry_run() -> None:
    results = lt.apply_runtime([lt.Write("/tmp/example", "1")], execute=False)
    text = lt.format_apply_results(results, executed=False)
    assert "dry run" in text
    assert "No runtime settings written" in text


def test_permanent_files_use_etc_paths(tmp_path: Path) -> None:
    findings = [
        lt.Finding(
            key="x",
            title="x",
            status="info",
            detail="x",
            sysctl=(("vm.page-cluster", "0"),),
            udev=('ACTION=="add", KERNEL=="x"',),
            service=("echo 1 > /sys/example",),
        )
    ]
    files = lt.permanent_files(findings, tmp_path)
    assert tmp_path / "sysctl.d" / lt.SYSCTL_CONF in files
    assert tmp_path / "udev" / "rules.d" / lt.UDEV_RULES in files
    assert tmp_path / "systemd" / "system" / lt.SERVICE_UNIT in files


def test_report_dict_is_json_serializable(snapshot) -> None:
    data = snapshot(
        host="test",
        ncpu=2,
        latency=lt.Latency(p50_us=100, p95_us=200, p99_us=300, max_us=400, samples=10),
    )
    findings = lt.evaluate(data)
    payload = lt.report_as_dict(data, findings)
    encoded = json.dumps(payload)
    assert "test" in encoded


def test_dataclasses_are_frozen(snapshot) -> None:
    written = lt.Write("/sys/example", "1")
    with pytest.raises(dataclasses.FrozenInstanceError):
        written.value = "2"  # type: ignore[misc]


# --- Parser edge cases -----------------------------------------------------


@pytest.mark.parametrize(
    ("text", "names", "expected"),
    [
        (
            "   8       0 sda 10 20 30 40 50 60 70 80 0 0 0\n",
            {"sda"},
            {"sda": (10, 30, 50, 70)},
        ),
        ("short line\n", {"sda"}, {}),
        ("   8 0 sdb 1 2 3 4 5 6 7 8\n", {"sda"}, {}),
        ("   8 0 sda x 2 3 4 5 6 7 8\n", {"sda"}, {}),
        (
            "   8 0 sda 1 2 3 4 5 6 7 8 9\n   8 16 sdb 2 3 4 5 6 7 8 9 10\n",
            {"sda", "sdb"},
            {"sda": (1, 3, 5, 7), "sdb": (2, 4, 6, 8)},
        ),
    ],
)
def test_parse_diskstats(
    text: str, names: set[str], expected: dict[str, tuple[int, int, int, int]]
) -> None:
    assert lt.parse_diskstats(text, names) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            (
                "Inter-|   Receive                                                |  Transmit\n"
                " face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets\n"
                "    lo: 1000 1 0 0 0 0 0 0 2000 1\n"
                "  eth0: 2048 1 0 0 0 0 0 0 4096 1\n"
                "  wlan0: 1024 1 0 0 0 0 0 0 2048 1\n"
            ),
            (3072, 6144),
        ),
        ("  eth0: not-a-number 1 2 3 4 5 6 7 8\n", (0, 0)),
        ("  eth0: 1 2 3\n", (0, 0)),
        ("no colon here\n", (0, 0)),
        ("", (0, 0)),
    ],
)
def test_parse_netdev(text: str, expected: tuple[int, int]) -> None:
    assert lt.parse_netdev(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", {}),
        ("garbage\n", {}),
        (" 12: 1 2 3\n", {}),
        (" 12:\n", {}),
        (" 12: 1 2 3 ERR\n", {}),
        (" 12: 1 2 3 456\n", {}),
        (" 12: 1 2 3 xhci_hcd\n 13: 4 5 6 xhci_hcd\n", {"xhci_hcd": 21}),
    ],
)
def test_parse_interrupts_edge_cases(text: str, expected: dict[str, int]) -> None:
    assert lt.parse_interrupts(text) == expected


@pytest.mark.parametrize(
    ("values", "q", "expected"),
    [
        ([], 50, 0.0),
        ([7], 99, 7.0),
        ([1, 2, 3, 4], 0, 1.0),
        ([1, 2, 3, 4], 100, 4.0),
        ([1, 2, 3, 4], 75, 3.25),
    ],
)
def test_percentile_edges(values: list[float], q: float, expected: float) -> None:
    assert lt.percentile(values, q) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", ""),
        ("   ", ""),
        ("[one] two [three]", "one"),
        ("only", "only"),
    ],
)
def test_bracket_value_edges(text: str, expected: str) -> None:
    assert lt.bracket_value(text) == expected


def test_human_units_and_scope_and_has_actions() -> None:
    assert lt.human_bytes(1536) == "1.5 KiB"
    assert lt.human_bytes(1024**5) == "1.0 PiB"
    finding = lt.Finding(
        key="x",
        title="x",
        status="info",
        detail="x",
        writes=(lt.Write("/sys/x", "1"),),
        sysctl=(("vm.x", "1"),),
        udev=("rule",),
        modprobe=(("module", "a=1"),),
        service=("cmd",),
        cmdline="preempt=full",
    )
    assert finding.has_actions
    assert finding.scope == "runtime, sysctl, udev, modprobe, service, cmdline"
    assert not lt.Finding(key="x", title="x", status="ok", detail="x").has_actions


# --- Collectors ------------------------------------------------------------


def test_collect_block_names_skips_virtual_devices(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("sda", "nvme0n1", "loop0", "ram0", "zram0", "dm-0", "md0", "sr0"):
        (tmp_path / "block" / name).mkdir(parents=True)
    monkeypatch.setitem(lt._collect_block_names.__globals__, "SYS", tmp_path)
    assert lt._collect_block_names() == {"sda", "nvme0n1"}


def test_collect_governors_counts_online_cpus(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for cpu, governor in ((0, "powersave"), (1, "powersave"), (2, "performance")):
        path = tmp_path / "devices/system/cpu" / f"cpu{cpu}" / "cpufreq"
        path.mkdir(parents=True)
        (path / "scaling_governor").write_text(governor + "\n")
    empty = tmp_path / "devices/system/cpu/cpu3/cpufreq"
    empty.mkdir(parents=True)
    (empty / "scaling_governor").write_text("\n")
    monkeypatch.setitem(lt.collect_governors.__globals__, "SYS", tmp_path)
    assert lt.collect_governors() == (("performance", 1), ("powersave", 2))


def test_collect_epps_reads_cpu_numbers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for cpu, epp in ((0, "power"), (1, "balance_performance")):
        path = tmp_path / "devices/system/cpu" / f"cpu{cpu}" / "cpufreq"
        path.mkdir(parents=True)
        (path / "energy_performance_preference").write_text(epp + "\n")
    bad = tmp_path / "devices/system/cpu/notacpu/cpufreq"
    bad.mkdir(parents=True)
    (bad / "energy_performance_preference").write_text("power\n")
    monkeypatch.setitem(lt.collect_epps.__globals__, "SYS", tmp_path)
    assert lt.collect_epps() == ((0, "power"), (1, "balance_performance"))


def test_collect_block_devices_parses_queue_attributes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    good = tmp_path / "block" / "sda" / "queue"
    good.mkdir(parents=True)
    (good / "scheduler").write_text("[mq-deadline] none\n")
    (good / "rotational").write_text("1\n")
    (good / "read_ahead_kb").write_text("1024\n")

    missing = tmp_path / "block" / "nvme0n1" / "queue"
    missing.mkdir(parents=True)
    (missing / "scheduler").write_text("none\n")

    monkeypatch.setitem(lt.collect_block_devices.__globals__, "SYS", tmp_path)
    assert lt.collect_block_devices() == (
        lt.BlockDevice(
            name="sda",
            rotational=True,
            scheduler="mq-deadline",
            read_ahead_kb=1024,
        ),
    )


def test_collect_cpuidle_skips_invalid_states(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "devices/system/cpu/cpu0/cpuidle"
    (base / "state-not-a-number").mkdir(parents=True)
    incomplete = base / "state1"
    incomplete.mkdir()
    (incomplete / "name").write_text("C1\n")
    monkeypatch.setitem(lt.collect_cpuidle.__globals__, "SYS", tmp_path)
    assert lt.collect_cpuidle(tmp_path) == ()


def test_collect_processes_groups_and_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output = (
        " 50.0 1000 firefox\n"
        " 25.0 500 firefox\n"
        " 10.0 4000 compiler\n"
        " 5.0 200 bash\n"
        "malformed line\n"
        "x 1 bad\n"
        " 1.0 100 \n"
    )

    def run(command, **kwargs):
        return lt.subprocess.CompletedProcess(command, 0, output, "")

    monkeypatch.setattr(lt.subprocess, "run", run)
    by_cpu, by_rss = lt.collect_processes(limit=2)
    assert [(group.name, group.count) for group in by_cpu] == [
        ("firefox", 2),
        ("compiler", 1),
    ]
    assert by_cpu[0].cpu_pct == pytest.approx(75.0)
    assert by_cpu[0].rss_kib == 1500
    assert [group.name for group in by_rss] == ["compiler", "firefox"]
    assert by_cpu[1].name == "compiler"


def test_collect_processes_handles_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing(command, **kwargs):
        raise OSError("ps missing")

    monkeypatch.setattr(lt.subprocess, "run", missing)
    assert lt.collect_processes() == ((), ())

    def timeout(command, **kwargs):
        raise lt.subprocess.TimeoutExpired(command, 5)

    monkeypatch.setattr(lt.subprocess, "run", timeout)
    assert lt.collect_processes() == ((), ())

    def failed(command, **kwargs):
        return lt.subprocess.CompletedProcess(command, 1, "", "error")

    monkeypatch.setattr(lt.subprocess, "run", failed)
    assert lt.collect_processes() == ((), ())


def test_collect_tuned_profile_and_verify(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_read_text = lt.collect_tuned_profile.__globals__["read_text"]

    def read_text(path, default=None):
        if "tuned" in str(path):
            return default
        return original_read_text(path, default)

    monkeypatch.setitem(lt.collect_tuned_profile.__globals__, "read_text", read_text)

    def run(command, **kwargs):
        if command[1] == "active":
            return lt.subprocess.CompletedProcess(
                command, 0, "Current active profile: desktop\n", ""
            )
        return lt.subprocess.CompletedProcess(
            command, 0, "Verification succeeded\n", ""
        )

    monkeypatch.setattr(lt.subprocess, "run", run)
    assert lt.collect_tuned_profile() == "desktop"
    assert lt.collect_tuned_verify() is True

    def mismatched(command, **kwargs):
        return lt.subprocess.CompletedProcess(command, 1, "Verification failed\n", "")

    monkeypatch.setattr(lt.subprocess, "run", mismatched)
    assert lt.collect_tuned_verify() is False

    def unknown(command, **kwargs):
        return lt.subprocess.CompletedProcess(command, 1, "", "")

    monkeypatch.setattr(lt.subprocess, "run", unknown)
    assert lt.collect_tuned_verify() is None

    def missing(command, **kwargs):
        raise OSError("no tuned")

    monkeypatch.setattr(lt.subprocess, "run", missing)
    assert lt.collect_tuned_profile() == ""
    assert lt.collect_tuned_verify() is None


# --- Evaluator branches ----------------------------------------------------


def test_evaluate_load_wakeup_latency_statuses(snapshot) -> None:
    assert (
        {
            f.key: f
            for f in lt.evaluate_load(
                snapshot(latency=lt.Latency(1, 2, 20_000, 30_000, 10))
            )
        }
    )["wakeup-latency"].status == "crit"
    assert (
        {
            f.key: f
            for f in lt.evaluate_load(
                snapshot(latency=lt.Latency(1, 2, 6_000, 30_000, 10))
            )
        }
    )["wakeup-latency"].status == "warn"
    assert (
        {
            f.key: f
            for f in lt.evaluate_load(snapshot(latency=lt.Latency(1, 2, 100, 300, 10)))
        }
    )["wakeup-latency"].status == "ok"


def test_evaluate_load_mentions_biggest_group(snapshot) -> None:
    groups = (lt.ProcGroup("ffmpeg", 4, 320.0, 1024 * 1024),)
    finding = lt.evaluate_load(snapshot(top_cpu=groups))[0]
    assert "ffmpeg" in finding.detail


def test_evaluate_memory_warning_and_ok(snapshot) -> None:
    warning = lt.evaluate_memory(
        snapshot(
            mem_total_kib=100 * 1024,
            mem_available_kib=10 * 1024,
            swap_total_kib=1024,
            swap_free_kib=0,
        )
    )[0]
    assert warning.status == "warn"
    ok = lt.evaluate_memory(
        snapshot(
            mem_total_kib=8 * 1024 * 1024,
            mem_available_kib=6 * 1024 * 1024,
            swap_total_kib=2 * 1024 * 1024,
            swap_free_kib=2 * 1024 * 1024,
            zram_disksize=1024 * 1024,
            zram_data=1024,
        )
    )[0]
    assert ok.status == "ok"
    assert "zram0" in ok.detail


def test_evaluate_usb_disabled_runtime_suspend_is_ok(snapshot) -> None:
    device = lt.UsbInput("Kbd", "1234", "5678", "on", 0, "/sys/usb/1")
    findings = {f.key: f for f in lt.evaluate_usb(snapshot(usb_inputs=(device,)))}
    assert findings["usb-input-power"].status == "ok"


def test_evaluate_cpu_governor_variants(snapshot) -> None:
    powersave = {
        f.key: f
        for f in lt.evaluate_cpu(
            snapshot(intel_pstate=True, governors=(("powersave", 2),))
        )
    }
    assert powersave["cpu-governor"].status == "ok"

    performance = {
        f.key: f
        for f in lt.evaluate_cpu(
            snapshot(intel_pstate=True, governors=(("performance", 2),))
        )
    }
    assert performance["cpu-governor"].status == "info"
    assert performance["cpu-governor"].title == "CPU governor is pinned to performance"

    other = {
        f.key: f
        for f in lt.evaluate_cpu(
            snapshot(intel_pstate=True, governors=(("schedutil", 2),))
        )
    }
    assert other["cpu-governor"].title == "CPU governor is non-default"


def test_evaluate_cpu_epp_ok_and_platform_profile(snapshot) -> None:
    findings = {
        f.key: f
        for f in lt.evaluate_cpu(
            snapshot(
                epps=((0, "balance_performance"),),
                platform_profile="low-power",
            )
        )
    }
    assert findings["cpu-epp"].status == "ok"
    assert findings["platform-profile"].target == "balanced"
    assert findings["platform-profile"].apply_by_default is False

    throughput = {
        f.key: f
        for f in lt.evaluate_cpu(
            snapshot(epps=(), platform_profile="quiet"), "throughput"
        )
    }
    assert throughput["platform-profile"].target == "performance"
    assert throughput["platform-profile"].apply_by_default is True


def test_evaluate_cpu_preempt_thermal_and_watchdog(snapshot) -> None:
    findings = {
        f.key: f
        for f in lt.evaluate_cpu(
            snapshot(
                preempt="none",
                thermal_max_c=105.0,
                nmi_watchdog=1,
                cpuidle=(lt.CpuIdleState(3, "C3", 5000, True),),
            )
        )
    }
    assert findings["preempt-mode"].cmdline == "preempt=full"
    assert findings["cpu-thermal"].status == "crit"
    assert findings["nmi-watchdog"].sysctl == (("kernel.nmi_watchdog", "0"),)

    full = {
        f.key: f for f in lt.evaluate_cpu(snapshot(preempt="full", thermal_max_c=95.0))
    }
    assert full["preempt-mode"].status == "ok"
    assert full["cpu-thermal"].status == "warn"


def test_evaluate_storage_io_zram_dirty_thp_swappiness(snapshot) -> None:
    findings = {
        f.key: f
        for f in lt.evaluate_storage(
            snapshot(
                psi_io_some=30.0,
                zram_disksize=1024**3,
                page_cluster=2,
                dirty_bytes=1024**3,
                dirty_background_bytes=512 * 1024**2,
                thp="always",
                swappiness=10,
                psi_mem_some=20.0,
            )
        )
    }
    assert findings["io-pressure"].status == "warn"
    assert findings["zram-page-cluster"].sysctl == (("vm.page-cluster", "0"),)
    assert findings["dirty-writeback"].sysctl[0] == (
        "vm.dirty_bytes",
        str(256 * 1024 * 1024),
    )
    assert findings["thp"].target == "madvise"
    assert findings["swappiness"].sysctl == (("vm.swappiness", "100"),)
    assert findings["block-scheduler"].status == "ok"


def test_evaluate_general_sysctl_findings(snapshot) -> None:
    findings = {
        f.key: f
        for f in lt.evaluate_general(
            snapshot(
                inotify_watches=1024,
                max_map_count=65530,
                autogroup=0,
                perf_event_paranoid=3,
                tuned_profile="desktop",
                tuned_verified=True,
            )
        )
    }
    assert findings["inotify-watches"].sysctl == (
        ("fs.inotify.max_user_watches", "524288"),
    )
    assert findings["max-map-count"].sysctl == (("vm.max_map_count", "1048576"),)
    assert findings["sched-autogroup"].sysctl == (
        ("kernel.sched_autogroup_enabled", "1"),
    )
    assert findings["perf-paranoid"].apply_by_default is False
    assert "Settings match" in findings["tuned-profile"].detail


def test_evaluate_general_tuned_profile_mismatch(snapshot) -> None:
    finding = {
        f.key: f
        for f in lt.evaluate_general(
            snapshot(tuned_profile="throughput-performance"), "balanced"
        )
    }["tuned-profile"]
    assert finding.title == "TuneD profile does not match the selected policy"
    assert finding.target == "tuned-adm profile balanced"

    matching = {
        f.key: f for f in lt.evaluate_general(snapshot(tuned_profile="desktop"))
    }["tuned-profile"]
    assert "Settings match" not in matching.detail


def test_evaluate_kernel_log_variants(snapshot) -> None:
    findings = {
        f.key: f
        for f in lt.evaluate_kernel_log(
            snapshot(
                amdgpu_errors=("amdgpu: ring timeout",),
                hard_warnings=("soft lockup",),
            )
        )
    }
    assert findings["amdgpu-errors"].status == "warn"
    assert findings["kernel-warnings"].status == "crit"
    assert "kernel-tainted" not in findings

    tainted = {f.key: f for f in lt.evaluate_kernel_log(snapshot(taint=512))}
    assert tainted["kernel-tainted"].status == "info"


def test_verdict_branches(snapshot) -> None:
    def finding(key: str, status: str) -> lt.Finding:
        return lt.Finding(key=key, title=key, status=status, detail="")

    assert "OOM" in lt.verdict(
        snapshot(),
        [finding("cpu-saturated", "crit"), finding("memory-pressure", "crit")],
    )
    assert "Memory exhaustion" in lt.verdict(
        snapshot(), [finding("memory-pressure", "crit")]
    )
    assert "CPU saturation" in lt.verdict(
        snapshot(), [finding("cpu-saturated", "crit")]
    )
    assert "kernel logged hard warnings" in lt.verdict(
        snapshot(), [finding("kernel-warnings", "crit")]
    )
    assert "USB input device" in lt.verdict(
        snapshot(), [finding("usb-reconnect", "warn")]
    )
    assert "Scheduler wakeup latency" in lt.verdict(
        snapshot(latency=lt.Latency(1, 2, 25_000, 30_000, 10)), []
    )
    assert "No single dominant cause" in lt.verdict(snapshot(), [])


# --- Builders and planning -------------------------------------------------


def test_build_udev_rules_dedupes_and_handles_empty() -> None:
    rule = 'ACTION=="add", KERNEL=="x"'
    findings = [
        lt.Finding(key="a", title="a", status="info", detail="", udev=(rule,)),
        lt.Finding(key="b", title="b", status="info", detail="", udev=(rule,)),
    ]
    content = lt.build_udev_rules(findings)
    assert content.count(rule) == 1
    assert lt.MANAGED_MARKER in content
    assert lt.build_udev_rules([]) == ""


def test_build_modprobe_conf_and_empty() -> None:
    findings = [
        lt.Finding(
            key="a",
            title="a",
            status="info",
            detail="",
            modprobe=(("usbcore", "autosuspend=-1"),),
        ),
        lt.Finding(
            key="b",
            title="b",
            status="info",
            detail="",
            modprobe=(("usbcore", "usbfs_memory_mb=16"),),
        ),
    ]
    content = lt.build_modprobe_conf(findings)
    assert "options usbcore autosuspend=-1 usbfs_memory_mb=16" in content
    assert lt.MANAGED_MARKER in content
    assert lt.build_modprobe_conf([]) == ""


def test_build_service_unit_dedupes_and_handles_empty() -> None:
    findings = [
        lt.Finding(key="a", title="a", status="info", detail="", service=("cmd",)),
        lt.Finding(key="b", title="b", status="info", detail="", service=("cmd",)),
    ]
    content = lt.build_service_unit(findings)
    assert content.count("ExecStart=/bin/sh -c 'cmd'") == 1
    assert lt.build_service_unit([]) == ""


def test_permanent_files_includes_modprobe_and_skips_empty(tmp_path: Path) -> None:
    findings = [
        lt.Finding(
            key="a",
            title="a",
            status="info",
            detail="",
            modprobe=(("usbcore", "autosuspend=-1"),),
        )
    ]
    files = lt.permanent_files(findings, tmp_path)
    assert tmp_path / "modprobe.d" / lt.MODPROBE_CONF in files
    assert len(files) == 1
    assert lt.permanent_files([], tmp_path) == {}


def test_plan_managed_file_remove_and_skip(tmp_path: Path) -> None:
    managed = tmp_path / "managed.conf"
    managed.write_text(f"# {lt.MANAGED_MARKER}\nx = 1\n")
    removed = lt.plan_managed_file(managed, "")
    assert removed.action == "remove"
    assert removed.old
    assert "-x = 1" in removed.diff

    unmanaged = tmp_path / "unmanaged.conf"
    unmanaged.write_text("x = 1\n")
    skipped = lt.plan_managed_file(unmanaged, "")
    assert skipped.action == "skip"
    assert "not managed" in skipped.note

    absent = lt.plan_managed_file(tmp_path / "absent.conf", "")
    assert absent.action == "skip"
    assert absent.note == ""


def test_plan_permanent_unlinks_stale_service(tmp_path: Path) -> None:
    sysdir = tmp_path / "systemd" / "system"
    wants = sysdir / "multi-user.target.wants"
    wants.mkdir(parents=True)
    link = wants / lt.SERVICE_UNIT
    link.symlink_to(sysdir / lt.SERVICE_UNIT)
    plan = lt.plan_permanent([], tmp_path)
    item = {entry.path: entry for entry in plan}[link]
    assert item.action == "unlink"
    assert "stale" in item.note
    results = lt.apply_plan(plan, tmp_path)
    assert (link, "removed") in results
    assert not link.is_symlink()


def test_plan_permanent_keeps_matching_service_symlink(tmp_path: Path) -> None:
    finding = lt.Finding(
        key="x", title="x", status="info", detail="", service=("echo 1",)
    )
    lt.apply_permanent([finding], tmp_path)
    plan = lt.plan_permanent([finding], tmp_path)
    wants = (
        tmp_path / "systemd" / "system" / "multi-user.target.wants" / lt.SERVICE_UNIT
    )
    assert {entry.path: entry for entry in plan}[wants].action == "unchanged"


def test_format_apply_results_executed_outcomes() -> None:
    results = [
        lt.ApplyResult(lt.Write("/sys/a", "1"), "applied"),
        lt.ApplyResult(lt.Write("/sys/b", "2"), "missing", "path does not exist"),
        lt.ApplyResult(lt.Write("/sys/c", "3"), "denied", "run with sudo"),
        lt.ApplyResult(lt.Write("/sys/d", "4"), "failed", "input/output error"),
    ]
    text = lt.format_apply_results(results, executed=True)
    assert "Runtime changes (-x)" in text
    assert "1 applied, 1 denied, 1 failed, 1 missing" in text
    assert "(run with sudo)" in text
    assert "Re-run with sudo" in text


def test_format_permanent_plan_verbose_and_empty() -> None:
    plan = [
        lt.PlannedFile(Path("/etc/a"), "unchanged"),
        lt.PlannedFile(Path("/etc/b"), "skip"),
        lt.PlannedFile(Path("/etc/c"), "remove", old="x", diff="-x\n"),
        lt.PlannedFile(Path("/etc/d"), "link", note="link note"),
    ]
    text = lt.format_permanent_plan(plan)
    assert "  - /etc/c" in text
    assert "  + /etc/d" in text
    assert "link note" in text
    assert "1 unchanged file(s)" in text
    verbose = lt.format_permanent_plan(plan, verbose=True)
    assert "  = /etc/a" in verbose
    assert "unchanged file(s)" not in verbose
    assert "no changes" in lt.format_permanent_plan([])


def test_format_rpm_conflicts_without_diff() -> None:
    conflict = lt.RpmConflict(
        path=Path("/etc/sysctl.d/a.conf.rpmnew"),
        base=Path("/etc/sysctl.d/a.conf"),
        kind="rpmnew",
        diff="",
    )
    text = lt.format_rpm_conflicts([conflict])
    assert "a.conf.rpmnew (rpmnew)" in text
    assert "rpmconf -a" in text


def test_format_report_rich_snapshot(snapshot) -> None:
    snapshot_value = snapshot(
        host="test",
        kernel="6.0",
        distro="Fedora",
        cpu_model="Example CPU",
        gpu="Example GPU",
        ncpu=8,
        tuned_profile="desktop",
        tuned_verified=False,
        latency=lt.Latency(100, 200, 300, 400, 10),
        bench=lt.Bench(1000.0, 1.0, 2.0, 8),
        irq_rates=(("xhci_hcd", 100.0),),
        top_cpu=(lt.ProcGroup("firefox", 2, 150.0, 1024),),
        thermal_max_c=45.0,
    )
    findings = [
        lt.Finding(
            key="warn-key",
            title="Warning",
            status="warn",
            detail="Detail text " * 12,
            current="current",
            target="target",
            writes=(lt.Write("/sys/x", "1"),),
        ),
        lt.Finding(
            key="aggr-key",
            title="Aggressive",
            status="info",
            detail="Aggressive detail",
            writes=(lt.Write("/sys/y", "1"),),
            apply_by_default=False,
        ),
        lt.Finding(key="ok-key", title="Fine", status="ok", detail="ok"),
    ]
    text = lt.format_report(snapshot_value, findings, "latency")
    assert "gpu      Example GPU" in text
    assert "tuned    desktop (verify failed)" in text
    assert "wakeup   p50 0.10 ms" in text
    assert "bench    memory copy 1000 MiB/s" in text
    assert "irqs     xhci_hcd 100/s" in text
    assert "top cpu  firefox 2x 150%" in text
    assert "thermal  45 C" in text
    assert "current: current" in text
    assert "target:  target" in text
    assert "warn-key" in text
    assert "aggr-key" in text
    assert "Aggressive tuning opportunities" in text


def test_format_report_empty_actions(snapshot) -> None:
    text = lt.format_report(snapshot(), [])
    assert "Tuning opportunities\n  none" in text
    assert "Aggressive tuning opportunities (--aggressive)\n  none" in text


# --- CLI -------------------------------------------------------------------


def test_parse_args_defaults_and_flags() -> None:
    args = lt.parse_args([])
    assert args.profile == "latency"
    assert args.execute is False
    assert args.permanent is False
    assert args.aggressive is False
    assert args.bench is False
    assert args.duration == 2.0
    assert args.etc == Path("/etc")
    assert args.json is False
    assert args.quiet is False
    assert args.verbose is False

    args = lt.parse_args(
        [
            "-x",
            "--permanent",
            "--aggressive",
            "--profile",
            "balanced",
            "--bench",
            "--duration",
            "0.5",
            "--etc",
            "/tmp/etc",
            "--json",
            "-q",
            "-v",
        ]
    )
    assert args.execute is True
    assert args.permanent is True
    assert args.aggressive is True
    assert args.profile == "balanced"
    assert args.bench is True
    assert args.duration == 0.5
    assert args.etc == Path("/tmp/etc")
    assert args.json is True
    assert args.quiet is True
    assert args.verbose is True


@pytest.mark.parametrize(
    "argv",
    [
        ["--profile", "turbo"],
        ["--duration", "soon"],
        ["--unknown"],
    ],
)
def test_parse_args_rejects_invalid_values(argv: list[str]) -> None:
    with pytest.raises(SystemExit):
        lt.parse_args(argv)
