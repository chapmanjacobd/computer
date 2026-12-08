#!/usr/bin/env pytest
"""Tests for the standalone ``wifi-uplink`` rescue script."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("wifi-uplink")

FAKE_NMCLI = """\
#!/bin/sh
[ -n "${FAKE_NMCLI_LOG:-}" ] && printf '%s\\n' "$*" >> "$FAKE_NMCLI_LOG"
case " $* " in
  *" -t -f NAME,TYPE,ACTIVE connection show "*)
    if [ -n "${FAKE_PROFILES-}" ]; then
      printf '%s\\n' "$FAKE_PROFILES"
    fi
    ;;
  *" -t -f NAME connection show --active "*)
    if [ -n "${FAKE_ACTIVE-}" ]; then
      printf '%s\\n' "$FAKE_ACTIVE"
    fi
    ;;
  *" -t -f NAME,DEVICE connection show --active "*)
    if [ -n "${FAKE_ACTIVE_PAIRS-}" ]; then
      printf '%s\\n' "$FAKE_ACTIVE_PAIRS"
    fi
    ;;
  *" -t -f DEVICE,TYPE device status "*)
    echo "wlan0:wifi"
    ;;
  *" -g IP4.ADDRESS device show wlan0 "*)
    echo "192.168.1.42/24"
    ;;
  *" -s -g 802-11-wireless-security.psk connection show home "*)
    echo "hunter2"
    ;;
  *" connection up home "*)
    if [ -n "${FAKE_NO_SECRETS_MARK:-}" ] && [ ! -e "$FAKE_NO_SECRETS_MARK" ]; then
      : > "$FAKE_NO_SECRETS_MARK"
      echo "Error: Connection 'home' is not available on device wlan0 because profile is not compatible with device (no secrets: No agents were available for this request.)" >&2
      exit 4
    fi
    echo "Connection successfully activated"
    ;;
  *" connection up work "*)
    echo "Error: failed to activate 'work'" >&2
    exit 4
    ;;
esac
exit 0
"""

DEFAULT_PROFILES = (
    "home:802-11-wireless:yes\nwork:802-11-wireless:no\nwired:802-3-ethernet:no"
)


@pytest.fixture
def fake_uplink(tmp_path: Path) -> tuple[dict[str, str], Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    nmcli = bin_dir / "nmcli"
    nmcli.write_text(FAKE_NMCLI)
    nmcli.chmod(0o755)
    sudo = bin_dir / "sudo"
    sudo.write_text('#!/bin/sh\nexec "$@"\n')
    sudo.chmod(0o755)

    log_path = tmp_path / "nmcli.log"
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{bin_dir}{os.pathsep}{env['PATH']}",
            "NO_COLOR": "1",
            "FAKE_PROFILES": DEFAULT_PROFILES,
            "FAKE_ACTIVE": "home",
            "FAKE_ACTIVE_PAIRS": "home:wlan0",
            "FAKE_NMCLI_LOG": str(log_path),
        }
    )
    return env, log_path


def run_uplink(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_list_shows_only_wireless_profiles(fake_uplink) -> None:
    env, _ = fake_uplink

    result = run_uplink(env, "--list")

    assert result.returncode == 0, result.stderr
    assert result.stdout == "NAME  STATE\nhome  active\nwork  inactive\n"


def test_already_active_profile_is_not_restarted(fake_uplink) -> None:
    env, log_path = fake_uplink

    result = run_uplink(env)

    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert "'home' is already active on wlan0" in result.stderr
    assert "address on wlan0: 192.168.1.42/24" in result.stderr
    assert "connection up home" not in log_path.read_text()


def test_activates_first_profile_without_prompting(fake_uplink) -> None:
    env, log_path = fake_uplink
    env["FAKE_ACTIVE"] = ""
    env["FAKE_ACTIVE_PAIRS"] = ""
    env["WIFI_PICK"] = "0"

    result = run_uplink(env)

    assert result.returncode == 0, result.stderr
    assert "activating 'home'..." in result.stderr
    assert "restored 'home' on wlan0" in result.stderr
    assert "address on wlan0: 192.168.1.42/24" in result.stderr
    assert "connection up home" in log_path.read_text()


def test_repairs_a_profile_that_lost_its_secrets(fake_uplink, tmp_path: Path) -> None:
    env, log_path = fake_uplink
    env["FAKE_ACTIVE"] = ""
    env["FAKE_ACTIVE_PAIRS"] = ""
    env["FAKE_NO_SECRETS_MARK"] = str(tmp_path / "first-up-failed")
    env["WIFI_PICK"] = "0"

    result = run_uplink(env, "-v")

    assert result.returncode == 0, result.stderr
    assert "lost its stored passphrase; repairing the profile" in result.stderr
    assert "wifi-sec.psk ***" in result.stderr
    assert "hunter2" not in result.stderr
    calls = log_path.read_text()
    assert "connection modify home wifi-sec.psk hunter2 wifi-sec.psk-flags 0" in calls
    assert calls.count("connection up home") == 2


def test_no_profiles_prints_a_hint(fake_uplink) -> None:
    env, _ = fake_uplink
    env["FAKE_PROFILES"] = ""

    result = run_uplink(env)

    assert result.returncode == 1
    assert "no wireless connection profiles found" in result.stderr
    assert "nmcli device wifi connect" in result.stderr
