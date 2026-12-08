#!/usr/bin/env pytest
"""Integration tests for net-sample.py against the loopback interface."""

from __future__ import annotations

import csv
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("net-sample.py")
REPORT = Path(__file__).with_name("net-report.py")

pytestmark = pytest.mark.skipif(
    not shutil.which("ping") or not shutil.which("ethtool"),
    reason="net-sample needs ping and ethtool",
)


@pytest.fixture
def sample(tmp_path: Path) -> Path:
    out = tmp_path / "sample"
    env = os.environ.copy()
    env["NETDIAG_HOME"] = str(tmp_path / "state")
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--iface", "lo",
            "--duration", "0.4",
            "--interval", "0.2",
            "--targets", "loop=127.0.0.1",
            "--out", str(out),
        ],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return out


def test_writes_samples_with_the_report_header(sample: Path) -> None:
    with (sample / "samples.csv").open(newline="") as handle:
        rows = list(csv.reader(handle))

    assert rows[0] == [
        "ts", "iface", "operstate", "carrier_changes", "speed_mbps",
        "rx_bytes", "tx_bytes", "rx_packets", "tx_packets", "rx_errors",
        "tx_errors", "rx_dropped", "tx_dropped", "rx_missed",
        "softnet_dropped", "softnet_time_squeeze", "tcp_retrans",
        "tcp_lost_retrans", "tcp_timeouts", "tcp_out_segs",
    ]
    assert len(rows) >= 2
    assert all(len(row) == 20 for row in rows[1:])
    assert all(row[1] == "lo" for row in rows[1:])


def test_meta_and_targets_match_the_spec(sample: Path) -> None:
    meta = dict(
        line.split("=", 1)
        for line in (sample / "meta.txt").read_text().splitlines()
        if "=" in line
    )

    assert meta["iface"] == "lo"
    assert meta["duration"] == "0.4"
    assert int(meta["samples"]) >= 2
    assert "rx_MiB" in meta
    assert (sample / "targets.tsv").read_text() == "loop\t127.0.0.1\n"
    assert (sample / "pings" / "loop.log").exists()


def test_output_can_be_analyzed_by_net_report(sample: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(REPORT), "sample", str(sample)],
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "Samples:" in result.stdout
    assert "loop" in result.stdout
