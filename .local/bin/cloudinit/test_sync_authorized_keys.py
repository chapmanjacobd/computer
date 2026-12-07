"""Tests for sync-authorized-keys.py."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("sync-authorized-keys.py")


def load_module():
    spec = importlib.util.spec_from_file_location("sync_authorized_keys", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


sync = load_module()

KEY_OLD = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOLDKEY phone"
KEY_RSA = "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAACAQCnewkey xk@pakon-rsa4096"
KEY_OPTIONS = 'no-pty,command="/bin/true" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOPT restricted@host'

USER_DATA = f"""#cloud-config
users:
  - name: xk
    shell: /bin/bash
    ssh_authorized_keys:
      - {KEY_OLD}

enable_ssh: true
"""


@pytest.fixture
def authorized_keys(tmp_path: Path) -> Path:
    path = tmp_path / "authorized_keys"
    path.write_text(
        f"#ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOLINEON commented out\n"
        f"\n"
        f"   # indented comment\n"
        f"{KEY_RSA}\n"
        f"{KEY_OPTIONS}\n"
    )
    return path


@pytest.fixture
def user_data(tmp_path: Path) -> Path:
    path = tmp_path / "user-data"
    path.write_text(USER_DATA)
    return path


def test_read_keys_returns_only_active_keys_in_order(authorized_keys: Path) -> None:
    assert sync.read_keys(authorized_keys) == [KEY_RSA, KEY_OPTIONS]


def test_replace_blocks_uses_existing_indentation() -> None:
    new_text, blocks = sync.replace_blocks(USER_DATA, [KEY_RSA, KEY_OPTIONS])

    assert blocks == 1
    assert (
        "    ssh_authorized_keys:\n"
        f"      - {KEY_RSA}\n"
        f"      - {KEY_OPTIONS}\n"
        "\n"
        "enable_ssh: true\n"
    ) in new_text
    assert KEY_OLD not in new_text
    # Everything outside the block survives untouched.
    assert new_text.startswith("#cloud-config\nusers:\n  - name: xk\n    shell: /bin/bash\n")


def test_replace_blocks_follows_deeper_indentation() -> None:
    text = "users:\n  - name: xk\n      ssh_authorized_keys:\n        - old\n  - name: y\n"

    new_text, blocks = sync.replace_blocks(text, [KEY_RSA])

    assert blocks == 1
    assert new_text == f"users:\n  - name: xk\n      ssh_authorized_keys:\n        - {KEY_RSA}\n  - name: y\n"


def test_replace_blocks_returns_zero_without_block() -> None:
    text = "users:\n  - name: xk\n    shell: /bin/bash\n"

    assert sync.replace_blocks(text, [KEY_RSA]) == (text, 0)


def test_replace_blocks_preserves_missing_trailing_newline() -> None:
    text = USER_DATA.rstrip("\n")

    new_text, _ = sync.replace_blocks(text, [KEY_RSA])

    assert not new_text.endswith("\n")


def test_main_rewrites_user_data(authorized_keys: Path, user_data: Path) -> None:
    assert sync.main(["--authorized-keys", str(authorized_keys), "--user-data", str(user_data)]) == 0

    assert user_data.read_text() == (
        f"#cloud-config\nusers:\n  - name: xk\n    shell: /bin/bash\n"
        f"    ssh_authorized_keys:\n"
        f"      - {KEY_RSA}\n"
        f"      - {KEY_OPTIONS}\n"
        f"\n"
        f"enable_ssh: true\n"
    )


def test_main_is_idempotent(authorized_keys: Path, user_data: Path) -> None:
    assert sync.main(["--authorized-keys", str(authorized_keys), "--user-data", str(user_data)]) == 0
    once = user_data.read_text()

    assert sync.main(["--authorized-keys", str(authorized_keys), "--user-data", str(user_data)]) == 0

    assert user_data.read_text() == once


def test_main_dry_run_leaves_file_alone(authorized_keys: Path, user_data: Path, capsys) -> None:
    assert sync.main(["--authorized-keys", str(authorized_keys), "--user-data", str(user_data), "--dry-run"]) == 0

    assert user_data.read_text() == USER_DATA
    assert f"+      - {KEY_RSA}" in capsys.readouterr().out


def test_main_fails_without_active_keys(tmp_path: Path, user_data: Path) -> None:
    empty = tmp_path / "authorized_keys"
    empty.write_text("# only a comment\n\n")

    assert sync.main(["--authorized-keys", str(empty), "--user-data", str(user_data)]) != 0
    assert user_data.read_text() == USER_DATA


def test_main_fails_without_block(tmp_path: Path, authorized_keys: Path) -> None:
    plain = tmp_path / "user-data"
    plain.write_text("#cloud-config\n")

    assert sync.main(["--authorized-keys", str(authorized_keys), "--user-data", str(plain)]) != 0
    assert plain.read_text() == "#cloud-config\n"


def test_main_preserves_file_mode(authorized_keys: Path, user_data: Path) -> None:
    user_data.chmod(0o640)

    assert sync.main(["--authorized-keys", str(authorized_keys), "--user-data", str(user_data)]) == 0

    assert user_data.stat().st_mode & 0o777 == 0o640
