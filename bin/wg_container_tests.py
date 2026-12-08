#!/usr/bin/env pytest
"""Unit tests for wg-container state handling and dispatch."""

from __future__ import annotations

import importlib.machinery
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("wg-container")


def load_module():
    loader = importlib.machinery.SourceFileLoader("wg_container", str(SCRIPT))
    spec = importlib.util.spec_from_loader("wg_container", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def test_free_ip_skips_allocated_subnets(tmp_path: Path) -> None:
    module = load_module()
    state = tmp_path / "vpnIpPairs"
    state.write_text(
        "vpn home 10.200.0.0\n"
        "work office 10.200.2.0\n"
    )

    assert module.free_ip(state) == "1"


def test_free_ip_fails_when_all_are_used(tmp_path: Path) -> None:
    module = load_module()
    state = tmp_path / "vpnIpPairs"
    state.write_text(
        "".join(f"net{i} server{i} 10.200.{i}.0\n" for i in range(256))
    )

    with pytest.raises(SystemExit) as excinfo:
        module.free_ip(state)

    assert excinfo.value.code == 1


def test_used_ip_matches_the_netns_name(tmp_path: Path) -> None:
    module = load_module()
    state = tmp_path / "vpnIpPairs"
    state.write_text("vpn home 10.200.0.0\nwork office 10.200.4.0\n")

    assert module.used_ip(state, "work") == "10.200.4.0"
    assert module.used_ip(state, "vpn") == "10.200.0.0"


def test_used_ip_fails_for_an_unknown_netns(tmp_path: Path) -> None:
    module = load_module()
    state = tmp_path / "vpnIpPairs"
    state.write_text("vpn home 10.200.0.0\n")

    with pytest.raises(SystemExit) as excinfo:
        module.used_ip(state, "missing")

    assert excinfo.value.code == 2


def test_default_server_is_the_vpn_entry(tmp_path: Path) -> None:
    module = load_module()
    state = tmp_path / "vpnIpPairs"
    state.write_text("work office 10.200.4.0\nvpn home 10.200.0.0\n")

    assert module.default_server(state) == "home"


def test_remove_pair_removes_only_the_matching_name(tmp_path: Path) -> None:
    module = load_module()
    state = tmp_path / "vpnIpPairs"
    state.write_text("vpn home 10.200.0.0\nvpn2 other 10.200.1.0\n\n")

    module.remove_pair(state, "vpn")

    assert state.read_text() == "vpn2 other 10.200.1.0\n"


def test_list_formats_the_state_file(tmp_path: Path, capsys) -> None:
    module = load_module()
    state = tmp_path / "vpnIpPairs"
    state.write_text("vpn home 10.200.0.0\n")
    module.VPN_FILE = state

    assert module.main(["list"]) == 0

    output = capsys.readouterr().out
    assert "netnsName\tserver\t\tused ip" in output
    row = next(line for line in output.splitlines() if line.startswith("vpn "))
    assert row.split() == ["vpn", "home", "10.200.0.0"]


def test_help_and_unknown_commands(capsys) -> None:
    module = load_module()

    assert module.main(["help"]) == 0
    assert "wg-container direct" in capsys.readouterr().out

    assert module.main(["bogus"]) == 1
    assert "Usage: wg-container" in capsys.readouterr().err


def test_unknown_flag_returns_five() -> None:
    module = load_module()

    assert module.main(["-z"]) == 5
