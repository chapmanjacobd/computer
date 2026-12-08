#!/usr/bin/env pytest
"""Integration tests for net-snapshot.py against the loopback interface."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("net-snapshot.py")


@pytest.fixture
def snapshot(tmp_path: Path) -> Path:
    out = tmp_path / "snapshot"
    env = os.environ.copy()
    # Keep the test independent of optional tools such as ethtool, nstat or
    # tailscale: missing commands are skipped, just as they are in the field.
    env["PATH"] = ""
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--iface", "lo", "--no-sudo", "--out", str(out)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return out


def test_writes_parseable_metrics_for_the_interface(snapshot: Path) -> None:
    metrics = json.loads((snapshot / "metrics.json").read_text())

    assert metrics["iface"] == "lo"
    assert isinstance(metrics["rx_bytes"], int)
    assert metrics["rx_bytes"] >= 0
    assert isinstance(metrics["mtu"], int)
    assert metrics["mtu"] > 0
    assert isinstance(metrics["net_core_netdev_budget"], int)


def test_metrics_env_is_sourceable_and_matches_json(snapshot: Path) -> None:
    metrics = json.loads((snapshot / "metrics.json").read_text())
    values: dict[str, str] = {}
    for line in (snapshot / "metrics.env").read_text().splitlines():
        key, _, raw = line.partition("=")
        parts = shlex.split(raw)
        values[key] = parts[0] if parts else ""

    assert values["iface"] == "lo"
    assert values["rx_bytes"] == str(metrics["rx_bytes"])

    sourced = subprocess.run(
        ["/bin/bash", "-c", 'source "$1"; printf "%s" "$iface"', "_", str(snapshot / "metrics.env")],
        text=True,
        capture_output=True,
        check=False,
    )
    assert sourced.returncode == 0, sourced.stderr
    assert sourced.stdout == "lo"


def test_summary_and_raw_outputs_are_written(snapshot: Path) -> None:
    summary = (snapshot / "summary.txt").read_text()

    assert "iface:           lo (" in summary
    assert "rx/tx bytes:" in summary
    assert "sysctl:" in summary
    assert (snapshot / "ethtool-info.txt").exists()
    assert (snapshot / "meta.txt").exists()
