#!/usr/bin/env pytest
# SPDX-License-Identifier: WTFPL

"""Tests for fanctl."""

import importlib.machinery
import importlib.util
import io
import json
import sys
import types
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).with_name("fanctl")
_LOADER = importlib.machinery.SourceFileLoader("fanctl", str(_SCRIPT))
_SPEC = importlib.util.spec_from_loader("fanctl", _LOADER)
assert _SPEC is not None
fc = importlib.util.module_from_spec(_SPEC)
sys.modules["fanctl"] = fc
_LOADER.exec_module(fc)


def make_chip(root: Path, dirname: str, name: str, **files: object) -> Path:
    """Create a fake hwmon device with one attribute per keyword argument."""
    device = root / dirname
    device.mkdir(parents=True)
    (device / "name").write_text(f"{name}\n")
    for filename, value in files.items():
        (device / filename).write_text(f"{value}\n")
    return device


def find(channels: list[fc.Channel], key: str) -> fc.Channel:
    return next(channel for channel in channels if channel.key == key)


def test_discover_maps_pwm_fan_and_temperature(tmp_path: Path) -> None:
    make_chip(
        tmp_path,
        "hwmon0",
        "nct6798",
        pwm1=128,
        pwm1_enable=1,
        pwm1_temp_sel=2,
        pwm2=200,
        pwm2_enable=5,
        pwm2_temp_sel=7,
        fan1_input=1200,
        fan2_input=0,
        temp2_label="SYSTIN",
        temp2_input=26000,
        temp7_label="PECI Agent 0",
        temp7_input=66500,
    )
    channels = fc.discover(tmp_path)
    assert len(channels) == 2

    manual = find(channels, "nct6798:1")
    assert manual.value == 128
    assert manual.enable == 1
    assert manual.fan_rpm == 1200
    assert manual.temp_label == "SYSTIN"
    assert manual.temp_value == 26000
    assert manual.key == "nct6798:1"

    auto = find(channels, "nct6798:2")
    assert auto.enable == 5
    assert auto.fan_rpm == 0
    assert auto.temp_label == "PECI Agent 0"
    assert auto.temp_value == 66500


def test_discover_ignores_non_channel_pwm_files(tmp_path: Path) -> None:
    make_chip(
        tmp_path,
        "hwmon0",
        "nct6798",
        pwm1=100,
        pwm1_enable=1,
        pwm1_auto_point1_pwm=153,
        pwm1_auto_point1_temp=30000,
        pwm2_enable=5,  # enable without pwm must not become a channel
    )
    channels = fc.discover(tmp_path)
    assert [channel.pwm for channel in channels] == [1]


def test_discover_uses_plain_temp_name_when_label_missing(tmp_path: Path) -> None:
    make_chip(tmp_path, "hwmon0", "amdgpu", pwm1=90, pwm1_enable=1, temp1_input=37000)
    channels = fc.discover(tmp_path)
    assert channels[0].temp_label is None
    assert channels[0].temp_value is None


@pytest.mark.parametrize(
    ("percent", "expected"),
    [(0, 0), (1, 3), (33, 84), (50, 128), (99, 252), (100, 255)],
)
def test_percent_to_pwm(percent: int, expected: int) -> None:
    assert fc.percent_to_pwm(percent) == expected


@pytest.mark.parametrize(
    ("text", "raw", "expected"),
    [
        ("50%", False, 128),
        ("50%", True, 128),
        ("0%", False, 0),
        ("100%", False, 255),
        ("50", False, 128),
        ("0", False, 0),
        ("100", False, 255),
        ("128", True, 128),
        ("255", True, 255),
    ],
)
def test_parse_duty(text: str, raw: bool, expected: int) -> None:
    assert fc.parse_duty(text, raw=raw) == expected


@pytest.mark.parametrize("text", ["101", "256", "-1", "banana", "151%"])
def test_parse_duty_rejects_invalid(text: str) -> None:
    with pytest.raises(ValueError):
        fc.parse_duty(text)


def test_parse_duty_allows_full_raw_range_only_with_raw() -> None:
    with pytest.raises(ValueError):
        fc.parse_duty("255", raw=False)
    assert fc.parse_duty("255", raw=True) == 255


@pytest.mark.parametrize(
    ("enable", "expected"),
    [
        (0, "max"),
        (1, "manual"),
        (2, "thermal"),
        (3, "speed"),
        (5, "smart IV"),
        (9, "mode 9"),
    ],
)
def test_mode_label(enable: int | None, expected: str) -> None:
    assert fc.mode_label(enable) == expected


def test_resolve_target_accepts_common_spellings(tmp_path: Path) -> None:
    make_chip(tmp_path, "hwmon0", "nct6798", pwm2=1, pwm2_enable=1)
    channels = fc.discover(tmp_path)
    for target in ("2", "pwm2", "nct6798:2", "nct6798/pwm2", "hwmon0:2", "hwmon0/pwm2"):
        assert fc.resolve_target(target, channels).key == "nct6798:2"


def test_resolve_target_rejects_ambiguous_index(tmp_path: Path) -> None:
    make_chip(tmp_path, "hwmon0", "nct6798", pwm1=1, pwm1_enable=1)
    make_chip(tmp_path, "hwmon1", "amdgpu", pwm1=1, pwm1_enable=1)
    channels = fc.discover(tmp_path)
    with pytest.raises(ValueError, match="ambiguous"):
        fc.resolve_target("1", channels)
    assert fc.resolve_target("amdgpu:1", channels).key == "amdgpu:1"


def test_resolve_target_reports_missing(tmp_path: Path) -> None:
    make_chip(tmp_path, "hwmon0", "nct6798", pwm1=1, pwm1_enable=1)
    channels = fc.discover(tmp_path)
    with pytest.raises(ValueError, match="no channel"):
        fc.resolve_target("nct6798:7", channels)


def test_set_manual_writes_mode_before_duty(tmp_path: Path) -> None:
    device = make_chip(tmp_path, "hwmon0", "nct6798", pwm1=10, pwm1_enable=5)
    channel = fc.discover(tmp_path)[0]
    fc.set_manual(channel, 64)
    assert (device / "pwm1_enable").read_text().strip() == "1"
    assert (device / "pwm1").read_text().strip() == "64"


def test_set_manual_rejects_out_of_range(tmp_path: Path) -> None:
    make_chip(tmp_path, "hwmon0", "nct6798", pwm1=10, pwm1_enable=1)
    channel = fc.discover(tmp_path)[0]
    with pytest.raises(ValueError, match="0..255"):
        fc.set_manual(channel, 256)


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({"pwm1": 1, "pwm1_enable": 5, "pwm1_auto_point1_pwm": 100}, 5),
        ({"pwm1": 1, "pwm1_enable": 2, "pwm1_target_temp": 50000}, 2),
        ({"pwm1": 1, "pwm1_enable": 1}, 2),
    ],
)
def test_auto_mode_for(tmp_path: Path, files: dict[str, int], expected: int) -> None:
    make_chip(tmp_path, "hwmon0", "nct6798", **files)
    channel = fc.discover(tmp_path)[0]
    assert fc.auto_mode_for(channel) == expected


def test_snapshot_keeps_only_manual_channels(tmp_path: Path) -> None:
    make_chip(
        tmp_path,
        "hwmon0",
        "nct6798",
        pwm1=64,
        pwm1_enable=1,
        pwm2=100,
        pwm2_enable=5,
    )
    channels = fc.discover(tmp_path)
    snapshot = fc.snapshot_channels(channels)
    assert snapshot == [{"chip": "nct6798", "pwm": 1, "enable": 1, "value": 64}]


def test_snapshot_roundtrip(tmp_path: Path) -> None:
    state = tmp_path / "boot.json"
    snapshot = [{"chip": "nct6798", "pwm": 2, "enable": 1, "value": 128}]
    fc.write_snapshot(state, snapshot)
    assert fc.read_snapshot(state) == snapshot


def test_read_snapshot_missing_and_corrupt(tmp_path: Path) -> None:
    assert fc.read_snapshot(tmp_path / "absent.json") == []
    broken = tmp_path / "broken.json"
    broken.write_text("{not json")
    assert fc.read_snapshot(broken) == []


def test_upsert_snapshot_replaces_channel() -> None:
    snapshot = [{"chip": "nct6798", "pwm": 1, "enable": 1, "value": 10}]
    updated = fc.upsert_snapshot(
        snapshot, {"chip": "nct6798", "pwm": 1, "enable": 1, "value": 99}
    )
    assert updated == [{"chip": "nct6798", "pwm": 1, "enable": 1, "value": 99}]


def make_channel(
    chip: str = "nct6798",
    pwm: int = 1,
    value: int | None = 128,
    enable: int | None = 1,
    fan_rpm: int | None = 1000,
    temp_label: str | None = "SYSTIN",
    temp_value: int | None = 26000,
    hwmon: Path | None = None,
) -> fc.Channel:
    """Build a Channel without touching sysfs."""
    return fc.Channel(
        chip=chip,
        hwmon=hwmon if hwmon is not None else Path("/nonexistent"),
        pwm=pwm,
        value=value,
        enable=enable,
        fan_rpm=fan_rpm,
        temp_index=None,
        temp_label=temp_label,
        temp_value=temp_value,
    )


@pytest.fixture
def fake_systemctl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Put a fake systemctl first on PATH and return its invocation log."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "systemctl.log"
    script = bin_dir / "systemctl"
    script.write_text(
        '#!/bin/sh\nprintf \'%s\\n\' "$*" >> "$SYSTEMCTL_LOG"\nexit "${SYSTEMCTL_EXIT:-0}"\n'
    )
    script.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("SYSTEMCTL_LOG", str(log))
    return log


def test_channel_properties() -> None:
    channel = fc.Channel(
        chip="nct6798",
        hwmon=Path("/sys/hwmon1"),
        pwm=2,
        value=128,
        enable=1,
        fan_rpm=900,
        temp_index=3,
        temp_label="SYSTIN",
        temp_value=26000,
    )
    assert channel.key == "nct6798:2"
    assert channel.pwm_path == Path("/sys/hwmon1/pwm2")
    assert channel.enable_path == Path("/sys/hwmon1/pwm2_enable")
    assert channel.duty_percent == 50


def test_read_helpers_handle_missing_and_invalid(tmp_path: Path) -> None:
    assert fc.read_int(tmp_path / "absent") is None
    invalid = tmp_path / "invalid"
    invalid.write_text("not a number\n")
    assert fc.read_int(invalid) is None
    number = tmp_path / "number"
    number.write_text(" 42 \n")
    assert fc.read_int(number) == 42
    assert fc.read_str(tmp_path / "absent") is None
    text = tmp_path / "text"
    text.write_text(" SYSTIN \n")
    assert fc.read_str(text) == "SYSTIN"


def test_write_attr_writes_value(tmp_path: Path) -> None:
    target = tmp_path / "pwm1"
    fc.write_attr(target, 128)
    assert target.read_text() == "128"


def test_duty_percent_none_and_rounding() -> None:
    assert fc.duty_percent(None) is None
    assert fc.duty_percent(0) == 0
    assert fc.duty_percent(128) == 50
    assert fc.duty_percent(255) == 100


def test_parse_duty_rejects_raw_out_of_range() -> None:
    with pytest.raises(ValueError, match="raw duty"):
        fc.parse_duty("256", raw=True)


def test_mode_label_none() -> None:
    assert fc.mode_label(None) == "-"


def test_discover_returns_empty_when_root_glob_fails() -> None:
    class BrokenRoot:
        def glob(self, pattern: str):
            raise OSError("gone")

    assert fc.discover(BrokenRoot()) == []


def test_discover_skips_devices_whose_pwm_glob_fails() -> None:
    class MissingPath:
        def read_text(self) -> str:
            raise OSError("gone")

    class BrokenDevice:
        name = "hwmon0"

        def __truediv__(self, other: object):
            return MissingPath()

        def glob(self, pattern: str):
            raise OSError("gone")

    class Root:
        def glob(self, pattern: str):
            return [BrokenDevice()]

    assert fc.discover(Root()) == []


def test_resolve_target_rejects_empty_and_malformed() -> None:
    with pytest.raises(ValueError, match="empty target"):
        fc.resolve_target("   ", [])
    with pytest.raises(ValueError, match="invalid target"):
        fc.resolve_target("nct6798:banana", [])


def test_set_auto_prefers_first_available_mode(tmp_path: Path) -> None:
    device = make_chip(tmp_path, "hwmon0", "nct6798", pwm1=128, pwm1_enable=1)
    channel = fc.discover(tmp_path)[0]

    assert fc.set_auto(channel) == 2
    assert (device / "pwm1_enable").read_text().strip() == "2"
    assert channel.enable == 2


def test_set_auto_falls_back_when_preferred_mode_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def writing(path: Path, value: int | str) -> None:
        if value == 2:
            raise OSError("unsupported")

    monkeypatch.setattr(fc, "write_attr", writing)
    channel = make_channel()

    assert fc.set_auto(channel) == 5
    assert channel.enable == 5


def test_set_auto_reports_all_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    def failing(path: Path, value: int | str) -> None:
        raise OSError("nope")

    monkeypatch.setattr(fc, "write_attr", failing)
    with pytest.raises(OSError, match="could not enable automatic control"):
        fc.set_auto(make_channel())


def test_set_max_uses_enable_when_available(tmp_path: Path) -> None:
    device = make_chip(tmp_path, "hwmon0", "nct6798", pwm1=64, pwm1_enable=1)
    channel = fc.discover(tmp_path)[0]
    fc.set_max(channel)
    assert (device / "pwm1_enable").read_text().strip() == "0"
    assert (device / "pwm1").read_text().strip() == "64"
    assert channel.enable == fc.FULL_SPEED


def test_set_max_falls_back_to_pwm_without_enable(tmp_path: Path) -> None:
    device = make_chip(tmp_path, "hwmon0", "nct6798", pwm1=64)
    channel = fc.discover(tmp_path)[0]
    fc.set_max(channel)
    assert (device / "pwm1").read_text().strip() == "255"
    assert channel.value == 255


def test_read_snapshot_ignores_non_list_and_bad_entries(tmp_path: Path) -> None:
    as_object = tmp_path / "object.json"
    as_object.write_text('{"chip": "nct6798"}')
    assert fc.read_snapshot(as_object) == []

    mixed = tmp_path / "mixed.json"
    mixed.write_text(
        """[
            1,
            {"chip": 1, "pwm": 1, "value": 1},
            {"chip": "nct6798", "pwm": "1", "value": 1},
            {"chip": "nct6798", "pwm": 1, "value": "1"},
            {"chip": "nct6798", "pwm": 1, "value": 64, "enable": "manual"},
            {"chip": "nct6798", "pwm": 2, "value": 200},
            {"chip": "amdgpu", "pwm": 1, "enable": 0, "value": 255}
        ]"""
    )
    assert fc.read_snapshot(mixed) == [
        {"chip": "nct6798", "pwm": 2, "enable": fc.MANUAL, "value": 200},
        {"chip": "amdgpu", "pwm": 1, "enable": 0, "value": 255},
    ]


def test_upsert_snapshot_appends_new_channel() -> None:
    snapshot = [{"chip": "nct6798", "pwm": 1, "enable": 1, "value": 10}]
    updated = fc.upsert_snapshot(
        snapshot, {"chip": "amdgpu", "pwm": 1, "enable": 1, "value": 99}
    )
    assert updated == [
        {"chip": "nct6798", "pwm": 1, "enable": 1, "value": 10},
        {"chip": "amdgpu", "pwm": 1, "enable": 1, "value": 99},
    ]


def test_remove_from_snapshot_drops_only_matching_channel() -> None:
    entries = [
        {"chip": "nct6798", "pwm": 1, "enable": 1, "value": 10},
        {"chip": "nct6798", "pwm": 2, "enable": 1, "value": 20},
    ]
    assert fc.remove_from_snapshot(entries, make_channel(pwm=1)) == [entries[1]]


def test_channel_from_entry_finds_live_channel(tmp_path: Path) -> None:
    make_chip(tmp_path, "hwmon0", "nct6798", pwm1=64, pwm1_enable=1)
    channels = fc.discover(tmp_path)
    found = fc.channel_from_entry(
        {"chip": "nct6798", "pwm": 1, "enable": 1, "value": 64}, channels
    )
    assert found is channels[0]
    assert (
        fc.channel_from_entry(
            {"chip": "nct6798", "pwm": 9, "enable": 1, "value": 64}, channels
        )
        is None
    )


def test_apply_entry_round_trips_manual_and_max(tmp_path: Path) -> None:
    device = make_chip(tmp_path, "hwmon0", "nct6798", pwm1=10, pwm1_enable=5)
    channel = fc.discover(tmp_path)[0]
    fc.apply_entry(channel, {"chip": "nct6798", "pwm": 1, "enable": 1, "value": 200})
    assert (device / "pwm1_enable").read_text().strip() == "1"
    assert (device / "pwm1").read_text().strip() == "200"

    fc.apply_entry(channel, {"chip": "nct6798", "pwm": 1, "enable": 0, "value": 200})
    assert (device / "pwm1_enable").read_text().strip() == "0"


def test_service_unit_text_and_executable_quoting() -> None:
    unit = fc.service_unit("/opt/fan tools/fanctl")
    assert unit.startswith("[Unit]\n")
    assert "After=systemd-modules-load.service" in unit
    assert "Type=oneshot" in unit
    assert "ExecStart='/opt/fan tools/fanctl' restore" in unit
    assert "WantedBy=multi-user.target" in unit
    assert (
        fc.service_unit("/usr/local/bin/fanctl").count(
            "ExecStart=/usr/local/bin/fanctl restore"
        )
        == 1
    )


def test_run_systemctl_missing_returns_false(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))

    assert fc.run_systemctl("daemon-reload") is False


def test_run_systemctl_passes_arguments(
    fake_systemctl: Path,
) -> None:
    assert fc.run_systemctl("enable", "fanctl.service") is True
    assert fake_systemctl.read_text().splitlines() == ["enable fanctl.service"]


def test_run_systemctl_failure_returns_false(
    fake_systemctl: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SYSTEMCTL_EXIT", "1")

    assert fc.run_systemctl("enable", "fanctl.service") is False
    assert fake_systemctl.read_text().splitlines() == ["enable fanctl.service"]


def test_install_boot_writes_snapshot_and_unit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_systemctl: Path
) -> None:
    snapshot = tmp_path / "boot.json"
    unit = tmp_path / "fanctl.service"
    monkeypatch.setattr(fc, "SNAPSHOT_PATH", snapshot)
    monkeypatch.setattr(fc, "UNIT_PATH", unit)

    entries = [{"chip": "nct6798", "pwm": 1, "enable": 1, "value": 64}]
    fc.install_boot(entries)

    assert fc.read_snapshot(snapshot) == entries
    assert "ExecStart=" in unit.read_text()
    assert fake_systemctl.read_text().splitlines() == [
        "daemon-reload",
        f"enable --now {fc.SERVICE_NAME}",
    ]


def test_install_boot_warns_when_enable_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_systemctl: Path,
) -> None:
    monkeypatch.setattr(fc, "SNAPSHOT_PATH", tmp_path / "boot.json")
    monkeypatch.setattr(fc, "UNIT_PATH", tmp_path / "fanctl.service")
    monkeypatch.setenv("SYSTEMCTL_EXIT", "1")

    fc.install_boot([])

    captured = capsys.readouterr()
    assert "could not enable fanctl.service" in captured.err
    assert "systemctl daemon-reload" in captured.err


def test_remove_boot_disables_and_deletes_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_systemctl: Path
) -> None:
    snapshot = tmp_path / "boot.json"
    unit = tmp_path / "fanctl.service"
    snapshot.write_text("[]")
    unit.write_text("unit")
    monkeypatch.setattr(fc, "SNAPSHOT_PATH", snapshot)
    monkeypatch.setattr(fc, "UNIT_PATH", unit)

    fc.remove_boot()

    assert not snapshot.exists()
    assert not unit.exists()
    assert fake_systemctl.read_text().splitlines() == [
        f"disable --now {fc.SERVICE_NAME}",
        "daemon-reload",
    ]


def test_remove_boot_tolerates_missing_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_systemctl: Path
) -> None:
    monkeypatch.setattr(fc, "SNAPSHOT_PATH", tmp_path / "absent.json")
    monkeypatch.setattr(fc, "UNIT_PATH", tmp_path / "absent.service")

    fc.remove_boot()

    assert fake_systemctl.read_text().splitlines() == [
        f"disable --now {fc.SERVICE_NAME}",
        "daemon-reload",
    ]


def test_restore_snapshot_without_entries(capsys: pytest.CaptureFixture[str]) -> None:
    assert fc.restore_snapshot([]) == 0
    assert "no saved fan settings" in capsys.readouterr().err


def test_restore_snapshot_applies_entries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = make_chip(tmp_path, "hwmon0", "nct6798", pwm1=10, pwm1_enable=5)
    channels = fc.discover(tmp_path)
    monkeypatch.setattr(fc, "discover", lambda: channels)
    entries = [
        {"chip": "nct6798", "pwm": 1, "enable": 1, "value": 77},
        {"chip": "nct6798", "pwm": 9, "enable": 1, "value": 77},
    ]
    assert fc.restore_snapshot(entries, timeout=0) == 1
    assert (device / "pwm1").read_text().strip() == "77"
    captured = capsys.readouterr()
    assert "restored 1 channel(s)" in captured.out
    assert "nct6798:9 not found" in captured.err


def test_restore_snapshot_times_out_without_channels(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(fc, "discover", list)
    entries = [{"chip": "nct6798", "pwm": 1, "enable": 1, "value": 77}]
    assert fc.restore_snapshot(entries, timeout=0) == 1
    assert "nct6798:1 not found" in capsys.readouterr().err


def test_restore_snapshot_counts_apply_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    channel = make_channel()
    monkeypatch.setattr(fc, "discover", lambda: [channel])

    def failing(channel: fc.Channel, entry: dict) -> None:
        raise OSError("write failed")

    monkeypatch.setattr(fc, "apply_entry", failing)
    entries = [{"chip": "nct6798", "pwm": 1, "enable": 1, "value": 77}]
    assert fc.restore_snapshot(entries) == 1
    assert "nct6798:1: write failed" in capsys.readouterr().err


def test_ensure_root_returns_when_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fc.os, "geteuid", lambda: 0)
    monkeypatch.setattr(fc.os, "execvpe", lambda *args: pytest.fail("must not re-exec"))
    fc.ensure_root(["set", "1", "50%"])


def test_ensure_root_refuses_recursive_reexec(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fc.os, "geteuid", lambda: 1000)
    monkeypatch.setenv("FANCTL_ROOT_REEXEC", "1")
    with pytest.raises(SystemExit, match="still not root"):
        fc.ensure_root(["status"])


def test_ensure_root_without_sudo_or_doas(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fc.os, "geteuid", lambda: 1000)
    monkeypatch.delenv("FANCTL_ROOT_REEXEC", raising=False)
    monkeypatch.setattr(fc.shutil, "which", lambda name: None)
    with pytest.raises(SystemExit, match="needs root"):
        fc.ensure_root(["set", "1", "50%"])


def test_ensure_root_reexecutes_through_sudo(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(fc.os, "geteuid", lambda: 1000)
    monkeypatch.delenv("FANCTL_ROOT_REEXEC", raising=False)
    monkeypatch.setattr(
        fc.shutil, "which", lambda name: "/usr/bin/sudo" if name == "sudo" else None
    )
    recorded: dict[str, object] = {}

    def execvpe(executable: str, argv: list[str], env: dict[str, str]) -> None:
        recorded.update(executable=executable, argv=argv, env=env)

    monkeypatch.setattr(fc.os, "execvpe", execvpe)
    fc.ensure_root(["set", "1", "50%"])
    assert recorded["executable"] == "/usr/bin/sudo"
    assert recorded["argv"] == [
        "/usr/bin/sudo",
        "-E",
        sys.executable,
        fc.os.path.realpath(fc.__file__),
        "set",
        "1",
        "50%",
    ]
    assert recorded["env"]["FANCTL_ROOT_REEXEC"] == "1"
    assert "requesting root through sudo" in capsys.readouterr().err


def test_format_temp_variants() -> None:
    assert fc.format_temp(make_channel(temp_value=None)) == "-"
    assert fc.format_temp(make_channel(temp_label="SYSTIN", temp_value=26000)) == (
        "SYSTIN 26.0\u00b0C"
    )
    assert (
        fc.format_temp(make_channel(temp_label="A very long label", temp_value=37000))
        == "A very long  37.0\u00b0C"
    )
    assert fc.format_temp(make_channel(temp_label=None, temp_value=42000)) == (
        "temp 42.0\u00b0C"
    )


def test_format_status_auto_manual_and_missing_values() -> None:
    manual = make_channel(pwm=1, value=128, enable=1, fan_rpm=1200)
    automatic = make_channel(
        chip="amdgpu",
        pwm=2,
        value=None,
        enable=2,
        fan_rpm=None,
        temp_value=None,
    )
    status = fc.format_status([manual, automatic])
    lines = status.splitlines()
    assert lines[0].startswith("CHIP")
    assert "nct6798" in lines[2]
    assert " 50%" in lines[2]
    assert "1200" in lines[2]
    assert "amdgpu" in lines[3]
    assert "thermal" in lines[3]
    assert " ?" in lines[3]
    assert "  -" in lines[3]
    assert fc.format_status([]).endswith("no pwm channels found")


def test_duty_bar_widths_and_none() -> None:
    assert fc.duty_bar(None, width=4) == "----"
    assert fc.duty_bar(0, width=4) == "----"
    assert fc.duty_bar(255, width=4) == "####"
    assert fc.duty_bar(128, width=1) == "#"
    assert fc.duty_bar(128, width=0) == ""


class FakeWindow:
    def __init__(self, height: int = 5, width: int = 20) -> None:
        self.height = height
        self.width = width
        self.calls: list[tuple[int, int, str, int, int]] = []

    def getmaxyx(self) -> tuple[int, int]:
        return self.height, self.width

    def addnstr(self, row: int, column: int, text: str, count: int, attr: int) -> None:
        self.calls.append((row, column, text, count, attr))


def test_safe_addstr_clips_and_skips_outside_rows() -> None:
    window = FakeWindow(height=3, width=10)
    fc.safe_addstr(window, 0, 0, "hello", 1)
    assert window.calls == [(0, 0, "hello", 9, 1)]
    fc.safe_addstr(window, -1, 0, "nope")
    fc.safe_addstr(window, 3, 0, "nope")
    fc.safe_addstr(window, 1, 10, "nope")
    assert len(window.calls) == 1


def test_safe_addstr_swallows_curses_errors() -> None:
    class FailingWindow(FakeWindow):
        def addnstr(
            self, row: int, column: int, text: str, count: int, attr: int
        ) -> None:
            raise fc.curses.error("bottom-right corner")

    fc.safe_addstr(FailingWindow(), 0, 0, "hello")


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        ([], {"command": None, "verbose": False}),
        (["status"], {"command": "status", "json": False}),
        (["status", "--json"], {"command": "status", "json": True}),
        (["tui"], {"command": "tui"}),
        (
            ["set", "2", "50%", "--raw", "--boot"],
            {
                "command": "set",
                "target": "2",
                "value": "50%",
                "raw": True,
                "boot": True,
            },
        ),
        (
            ["auto", "1", "2", "--boot"],
            {"command": "auto", "targets": ["1", "2"], "boot": True},
        ),
        (["max", "1", "pwm2"], {"command": "max", "targets": ["1", "pwm2"]}),
        (["save"], {"command": "save"}),
        (["restore"], {"command": "restore"}),
        (["unsave"], {"command": "unsave"}),
        (["watch"], {"command": "watch", "interval": 1.0}),
        (["watch", "--interval", "2.5"], {"command": "watch", "interval": 2.5}),
        (["-v", "status"], {"command": "status", "verbose": True}),
    ],
)
def test_build_parser_subcommands_and_defaults(
    argv: list[str], expected: dict[str, object]
) -> None:
    args = vars(fc.build_parser().parse_args(argv))
    for key, value in expected.items():
        assert args[key] == value


def test_main_status_text_and_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    make_chip(tmp_path, "hwmon0", "nct6798", pwm1=128, pwm1_enable=1)
    channels = fc.discover(tmp_path)
    monkeypatch.setattr(fc, "discover", lambda: channels)
    monkeypatch.setattr(
        fc, "ensure_root", lambda argv: pytest.fail("status must stay read-only")
    )

    assert fc.main(["status"]) == 0
    assert "nct6798" in capsys.readouterr().out

    assert fc.main(["status", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload == [
        {
            "key": "nct6798:1",
            "hwmon": "hwmon0",
            "chip": "nct6798",
            "pwm": 1,
            "mode": "manual",
            "enable": 1,
            "value": 128,
            "duty_percent": 50,
            "fan_rpm": None,
            "temp_label": None,
            "temp_millidegrees": None,
        }
    ]


def test_main_status_empty(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(fc, "discover", list)
    assert fc.main(["status"]) == 0
    assert "no pwm channels found" in capsys.readouterr().out


def test_main_rejects_unknown_arguments() -> None:
    with pytest.raises(SystemExit):
        fc.main(["bogus"])


def test_main_tui_requires_a_terminal(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(fc.sys, "stdin", io.StringIO())
    monkeypatch.setattr(fc.sys, "stdout", io.StringIO())
    assert fc.main([]) == 2
    assert fc.main(["tui"]) == 2
    assert "tui needs a terminal" in capsys.readouterr().err


def test_main_set_manual_and_boot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_systemctl: Path,
) -> None:
    device = make_chip(tmp_path, "hwmon0", "nct6798", pwm1=10, pwm1_enable=5)
    channels = fc.discover(tmp_path)
    snapshot = tmp_path / "boot.json"
    unit = tmp_path / "fanctl.service"
    monkeypatch.setattr(fc, "discover", lambda: channels)
    monkeypatch.setattr(fc, "ensure_root", lambda argv: None)
    monkeypatch.setattr(fc, "SNAPSHOT_PATH", snapshot)
    monkeypatch.setattr(fc, "UNIT_PATH", unit)

    assert fc.main(["set", "nct6798:1", "50%", "--boot"]) == 0
    assert (device / "pwm1").read_text().strip() == "128"
    assert fc.read_snapshot(snapshot) == [
        {"chip": "nct6798", "pwm": 1, "enable": 1, "value": 128}
    ]
    assert unit.exists()
    output = capsys.readouterr().out
    assert "manual at 50% (pwm=128)" in output
    assert "saved nct6798:1 for boot" in output


def test_main_auto_removes_and_keeps_boot_entries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_systemctl: Path,
) -> None:
    make_chip(
        tmp_path,
        "hwmon0",
        "nct6798",
        pwm1=10,
        pwm1_enable=1,
        pwm2=20,
        pwm2_enable=1,
    )
    channels = fc.discover(tmp_path)
    snapshot = tmp_path / "boot.json"
    unit = tmp_path / "fanctl.service"
    monkeypatch.setattr(fc, "discover", lambda: channels)
    monkeypatch.setattr(fc, "ensure_root", lambda argv: None)
    monkeypatch.setattr(fc, "SNAPSHOT_PATH", snapshot)
    monkeypatch.setattr(fc, "UNIT_PATH", unit)

    entries = [
        {"chip": "nct6798", "pwm": 1, "enable": 1, "value": 10},
        {"chip": "nct6798", "pwm": 2, "enable": 1, "value": 20},
    ]
    fc.write_snapshot(snapshot, entries)
    assert fc.main(["auto", "1", "--boot"]) == 0
    assert fc.read_snapshot(snapshot) == entries[1:]
    assert "nct6798:1: thermal" in capsys.readouterr().out

    fc.write_snapshot(snapshot, entries[:1])
    assert fc.main(["auto", "1", "--boot"]) == 0
    assert not snapshot.exists()
    assert not unit.exists()
    assert "removed last boot override" in capsys.readouterr().out


def test_main_max_sets_full_speed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    device = make_chip(tmp_path, "hwmon0", "nct6798", pwm1=10, pwm1_enable=1)
    channels = fc.discover(tmp_path)
    monkeypatch.setattr(fc, "discover", lambda: channels)
    monkeypatch.setattr(fc, "ensure_root", lambda argv: None)

    assert fc.main(["max", "1"]) == 0
    assert (device / "pwm1_enable").read_text().strip() == "0"
    assert "full speed (pwm_enable=0)" in capsys.readouterr().out


def test_main_save_without_manual_channels(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(fc, "discover", lambda: [make_channel(enable=2)])
    monkeypatch.setattr(fc, "ensure_root", lambda argv: None)
    assert fc.main(["save"]) == 1
    assert "nothing to save" in capsys.readouterr().err


def test_main_save_installs_boot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_systemctl: Path,
) -> None:
    channels = [make_channel(pwm=1, value=64, enable=1)]
    snapshot = tmp_path / "boot.json"
    unit = tmp_path / "fanctl.service"
    monkeypatch.setattr(fc, "discover", lambda: channels)
    monkeypatch.setattr(fc, "ensure_root", lambda argv: None)
    monkeypatch.setattr(fc, "SNAPSHOT_PATH", snapshot)
    monkeypatch.setattr(fc, "UNIT_PATH", unit)

    assert fc.main(["save"]) == 0
    assert fc.read_snapshot(snapshot) == [
        {"chip": "nct6798", "pwm": 1, "enable": 1, "value": 64}
    ]
    assert unit.exists()
    output = capsys.readouterr().out
    assert "saved 1 channel(s)" in output
    assert "enabled fanctl.service" in output


def test_main_restore_returns_failure_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(fc, "ensure_root", lambda argv: None)
    monkeypatch.setattr(fc, "read_snapshot", list)
    monkeypatch.setattr(fc, "restore_snapshot", lambda entries: 2)
    assert fc.main(["restore"]) == 1
    monkeypatch.setattr(fc, "restore_snapshot", lambda entries: 0)
    assert fc.main(["restore"]) == 0


def test_main_unsave_removes_boot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_systemctl: Path,
) -> None:
    snapshot = tmp_path / "boot.json"
    unit = tmp_path / "fanctl.service"
    snapshot.write_text("[]")
    unit.write_text("unit")
    monkeypatch.setattr(fc, "ensure_root", lambda argv: None)
    monkeypatch.setattr(fc, "SNAPSHOT_PATH", snapshot)
    monkeypatch.setattr(fc, "UNIT_PATH", unit)

    assert fc.main(["unsave"]) == 0
    assert not snapshot.exists()
    assert not unit.exists()
    assert "removed" in capsys.readouterr().out


def test_main_watch_uses_interval(monkeypatch: pytest.MonkeyPatch) -> None:
    intervals: list[float] = []
    monkeypatch.setattr(fc, "watch", lambda interval: intervals.append(interval))
    assert fc.main(["watch", "--interval", "3"]) == 0
    assert intervals == [3.0]


def test_main_reports_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(fc, "discover", lambda: [make_channel()])
    monkeypatch.setattr(fc, "ensure_root", lambda argv: None)

    def denied(channel: fc.Channel, value: int) -> None:
        raise PermissionError("read-only file system")

    monkeypatch.setattr(fc, "set_manual", denied)
    assert fc.main(["set", "1", "50%"]) == 1
    captured = capsys.readouterr()
    assert "read-only file system" in captured.err
    assert "writes to /sys need root" in captured.err


def test_watch_prints_until_interrupted(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(fc, "discover", list)
    monkeypatch.setattr(fc, "time", types.SimpleNamespace(sleep=_interrupt))
    fc.watch(1.5)
    output = capsys.readouterr().out
    assert "no pwm channels found" in output
    assert "refresh 1.5s - Ctrl-C to quit" in output


def _interrupt(seconds: float) -> None:
    raise KeyboardInterrupt
