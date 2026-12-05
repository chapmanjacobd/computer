import os
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest


def tmux_socket(socket_dir: Path) -> Path:
    return socket_dir / f"tmux-{os.getuid()}" / "default"


@pytest.fixture
def ambient_tmux(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[Path]:
    """Start a server outside the stock fixture and point TMUX at it."""
    socket_dir = tmp_path / "ambient/tmux"
    config_dir = tmp_path / "ambient/config"
    socket_dir.mkdir(parents=True)
    config_dir.mkdir()
    env = dict(
        os.environ,
        TMUX_TMPDIR=str(socket_dir),
        XDG_CONFIG_HOME=str(config_dir),
    )
    env.pop("TMUX", None)
    env.pop("TMUX_PANE", None)
    subprocess.run(
        ["tmux", "new-session", "-d", "-s", "ambient"],
        env=env,
        check=True,
        capture_output=True,
    )
    socket = tmux_socket(socket_dir)
    monkeypatch.setenv("TMUX", f"{socket},12345,0")
    monkeypatch.delenv("TMUX_PANE", raising=False)
    yield socket
    subprocess.run(
        ["tmux", "-S", str(socket), "kill-server"],
        check=False,
        capture_output=True,
    )


@pytest.fixture
def stock_tmux_with_ambient(
    ambient_tmux: Path, tmux_stock_environment: Path
) -> tuple[Path, Path]:
    return ambient_tmux, tmux_stock_environment


def test_stock_tmux_environment_ignores_inherited_tmux(
    stock_tmux_with_ambient: tuple[Path, Path],
) -> None:
    ambient_socket, _ = stock_tmux_with_ambient

    subprocess.run(["tmux", "new-session", "-d", "-s", "test"], check=True)

    sessions = subprocess.run(
        ["tmux", "list-sessions", "-F", "#{session_name}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    assert sessions == ["test"]

    subprocess.run(["tmux", "kill-server"], check=False)

    ambient = subprocess.run(
        ["tmux", "-S", str(ambient_socket), "has-session", "-t", "ambient"],
        check=False,
        capture_output=True,
    )
    assert ambient.returncode == 0
