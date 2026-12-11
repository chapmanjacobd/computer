#!/usr/bin/env pytest
"""Tests for net-tune planning and manifest handling."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).with_name("net-tune")


def load_module():
    loader = importlib.machinery.SourceFileLoader("net_tune", str(SCRIPT))
    spec = importlib.util.spec_from_loader("net_tune", loader)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_tune(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        text=True,
        capture_output=True,
        check=False,
    )


def test_dry_run_prints_a_plan_for_loopback() -> None:
    result = run_tune("--iface", "lo", "--cpu", "0")

    assert result.returncode == 0, result.stderr
    assert "interface:   lo" in result.stdout
    assert "target cpu:  0" in result.stdout
    assert "Dry run." in result.stdout or "No changes suggested." in result.stdout


def test_least_busy_cpu_is_chosen() -> None:
    result = run_tune("--iface", "lo")

    assert result.returncode == 0, result.stderr
    assert "target cpu:" in result.stdout
    assert "target cpu:  ?" not in result.stdout


def test_persist_requires_apply() -> None:
    result = run_tune("--iface", "lo", "--cpu", "0", "--persist")

    assert result.returncode == 1
    assert "--persist requires --apply" in result.stderr


def test_missing_interface_fails() -> None:
    result = run_tune("--iface", "definitely-not-an-interface", "--cpu", "0")

    assert result.returncode == 1
    assert "no such interface" in result.stderr


def test_help_succeeds() -> None:
    result = run_tune("--help")

    assert result.returncode == 0
    assert "Usage" in result.stdout or "usage" in result.stdout


def test_json_manifest_round_trips(tmp_path: Path) -> None:
    module = load_module()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        '{"old_sys": ["net.core.dev_weight=64"], "old_irq": []}'
    )

    loaded = module.load_manifest(manifest)

    assert loaded["old_sys"] == ["net.core.dev_weight=64"]
    assert loaded["old_irq"] == []


def test_legacy_shell_manifest_is_still_readable(tmp_path: Path) -> None:
    module = load_module()
    manifest = tmp_path / "tune-old.sh"
    manifest.write_text(
        "#!/usr/bin/env bash\n"
        "IFACE=lo\n"
        "CPU=0\n"
        "declare -a OLD_SYS=( 'net.core.dev_weight=64' )\n"
        "declare -a NEW_SYS=( 'net.core.dev_weight=128' )\n"
        "declare -a OLD_IRQ=()\n"
        "declare -a NEW_IRQ=()\n"
        "declare -a CREATED_FILES=( '/etc/new.conf' )\n"
        "declare -a EXISTING_FILES=( '/etc/old.conf|/var/backup/old.conf' )\n"
    )

    loaded = module.load_manifest(manifest)

    assert loaded["old_sys"] == ["net.core.dev_weight=64"]
    assert loaded["new_sys"] == ["net.core.dev_weight=128"]
    assert loaded["old_irq"] == []
    assert loaded["created_files"] == ["/etc/new.conf"]
    assert loaded["existing_files"] == [
        {"path": "/etc/old.conf", "backup": "/var/backup/old.conf"}
    ]
