#!/usr/bin/env pytest
"""Tests for the monitors wrapper using a fake kscreenctl."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).with_name("monitors")

OUTPUTS = [
    {
        "name": "HDMI-A-1",
        "connected": True,
        "enabled": False,
        "mode": {
            "resolution": {"width": 1920, "height": 1080},
            "refreshRate": 59.94,
        },
        "scale": 1,
        "position": {"x": 1920, "y": 0},
    },
    {
        "name": "eDP-1",
        "connected": True,
        "enabled": True,
        "mode": {
            "resolution": {"width": 1920, "height": 1080},
            "refreshRate": 60,
        },
        "scale": 1.25,
        "position": {"x": 0, "y": 0},
    },
    {
        "name": "DP-2",
        "connected": False,
        "enabled": False,
        "mode": None,
        "scale": 1,
        "position": {"x": 0, "y": 0},
    },
]

FAKE_KSCREENCTL = """\
#!/bin/sh
printf '%s\\n' "$*" >> "$FAKE_LOG"
case "$*" in
  "list-outputs --json") printf '%s\\n' "$FAKE_OUTPUTS" ;;
  "list-outputs --enabled --names") printf '%s\\n' "$FAKE_ENABLED" ;;
esac
exit 0
"""


def run_monitors(tmp_path: Path, *args: str) -> tuple[subprocess.CompletedProcess[str], str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "kscreenctl"
    fake.write_text(FAKE_KSCREENCTL)
    fake.chmod(0o755)
    log_path = tmp_path / "calls.log"

    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{bin_dir}{os.pathsep}{env['PATH']}",
            "FAKE_OUTPUTS": json.dumps(OUTPUTS),
            "FAKE_ENABLED": "eDP-1",
            "FAKE_LOG": str(log_path),
            "MONITOR_STATE_FILE": str(tmp_path / "cycle-state"),
        }
    )
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    calls = log_path.read_text() if log_path.exists() else ""
    return result, calls


def test_lists_outputs_as_a_table(tmp_path: Path) -> None:
    result, _ = run_monitors(tmp_path)

    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines[0].split() == ["OUTPUT", "STATE", "MODE", "SCALE", "POSITION"]
    assert lines[1].split() == ["HDMI-A-1", "off", "1920x1080@60", "1", "1920,0"]
    assert lines[2].split() == ["eDP-1", "on", "1920x1080@60", "1.25", "0,0"]
    assert lines[3].split() == ["DP-2", "off", "-", "1", "0,0"]


def test_only_enables_the_target_and_disables_others(tmp_path: Path) -> None:
    result, calls = run_monitors(tmp_path, "only", "HDMI-A-1", "1920x1080@60")

    assert result.returncode == 0, result.stderr
    assert "HDMI-A-1 set-enabled true" in calls
    assert "HDMI-A-1 set-mode 1920x1080@60" in calls
    assert "eDP-1 set-enabled false" in calls
    assert "HDMI-A-1 set-enabled false" not in calls


def test_extend_defaults_to_the_other_enabled_output(tmp_path: Path) -> None:
    result, calls = run_monitors(tmp_path, "extend", "HDMI-A-1")

    assert result.returncode == 0, result.stderr
    assert "HDMI-A-1 set-replica-of none" in calls
    assert "HDMI-A-1 right-of eDP-1" in calls


def test_mirror_uses_the_other_enabled_output(tmp_path: Path) -> None:
    result, calls = run_monitors(tmp_path, "mirror", "HDMI-A-1")

    assert result.returncode == 0, result.stderr
    assert "HDMI-A-1 set-replica-of eDP-1" in calls


def test_cycle_moves_through_states(tmp_path: Path) -> None:
    result, calls = run_monitors(tmp_path, "cycle")

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "cycle-state").read_text() == "EXTERNAL\n"
    assert "eDP-1 set-enabled false" in calls


def test_unknown_command_returns_two(tmp_path: Path) -> None:
    result, _ = run_monitors(tmp_path, "bogus")

    assert result.returncode == 2
    assert "unknown command: bogus" in result.stderr


def test_missing_kscreenctl_returns_127(tmp_path: Path) -> None:
    env = os.environ.copy()
    env["PATH"] = str(tmp_path / "empty")

    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 127
    assert "kscreenctl not found" in result.stderr
