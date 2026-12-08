#!/usr/bin/env pytest
"""Tests for net-loadtest.py using a local HTTP server for curl traffic."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("net-loadtest.py")
BLOB = b"x" * (1024 * 1024)

pytestmark = pytest.mark.skipif(
    not shutil.which("curl") or not shutil.which("ping") or not shutil.which("ethtool"),
    reason="net-loadtest needs curl, ping and ethtool",
)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Length", str(len(BLOB)))
        self.end_headers()
        self.wfile.write(BLOB)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def url() -> str:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    try:
        yield f"http://{host}:{port}/blob"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def run_loadtest(url: str, tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["NETDIAG_HOME"] = str(tmp_path / "state")
    return subprocess.run(
        [
            sys.executable, str(SCRIPT),
            "--iface", "lo",
            "--url", url,
            "--streams", "1",
            "--duration", "1",
            "--idle", "0",
            "--targets", "loop=127.0.0.1",
            "--out", str(tmp_path / "loadtest"),
            *args,
        ],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_curl_loadtest_records_throughput(url: str, tmp_path: Path) -> None:
    result = run_loadtest(url, tmp_path)

    assert result.returncode == 0, result.stderr
    assert "throughput:" in result.stdout
    assert "Results:" in result.stdout

    summary = dict(
        line.split("=", 1)
        for line in (tmp_path / "loadtest/summary.env").read_text().splitlines()
        if "=" in line
    )
    assert summary["iface"] == "lo"
    assert summary["streams"] == "1"
    assert float(summary["throughput_mbps"]) > 0
    assert (tmp_path / "loadtest/load/samples.csv").exists()
    assert (tmp_path / "loadtest/load/pings/loop.log").exists()


def test_requires_exactly_one_traffic_source(tmp_path: Path) -> None:
    env = os.environ.copy()
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--iface", "lo"],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 1
    assert "choose --iperf3-host or --url" in result.stderr


def test_rejects_non_positive_streams(tmp_path: Path) -> None:
    result = run_loadtest("http://127.0.0.1:1/", tmp_path, "--streams", "0")

    assert result.returncode == 1
    assert "streams must be a positive integer" in result.stderr
