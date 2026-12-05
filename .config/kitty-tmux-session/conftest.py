import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import session


@pytest.fixture
def tmux_stock_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[Path]:
    if shutil.which("tmux") is None:
        pytest.skip("tmux is not installed")
    (tmp_path / "config").mkdir()
    (tmp_path / "tmux").mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("TMUX_TMPDIR", str(tmp_path / "tmux"))
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.delenv("TMUX_PANE", raising=False)
    monkeypatch.setattr(session, "HOME", str(tmp_path))
    yield tmp_path
    socket = tmp_path / "tmux" / f"tmux-{os.getuid()}" / "default"
    subprocess.run(
        ["tmux", "-S", str(socket), "kill-server"],
        check=False,
        capture_output=True,
    )


@pytest.fixture
def tmux_environment(tmux_stock_environment: Path) -> Path:
    config = tmux_stock_environment / "config/tmux/tmux.conf"
    config.parent.mkdir(parents=True)
    config.write_text(
        "set -g base-index 1\nset -g pane-base-index 1\nset -g renumber-windows off\n"
    )
    return tmux_stock_environment


@pytest.fixture
def save_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[Path, Path]:
    """Point save_state at temporary state and stub out live desktop queries."""
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    state_file = state_dir / "state.json"
    monkeypatch.setattr(session, "STATE_DIR", state_dir)
    monkeypatch.setattr(session, "STATE_FILE", state_file)
    monkeypatch.setattr(session, "RESTORING_FILE", state_dir / "restoring")
    monkeypatch.setattr(session, "DRAFT_DIR", tmp_path / "drafts")
    monkeypatch.setattr(session, "kitty_sockets", lambda: ["socket"])
    monkeypatch.setattr(session, "live_kitty", lambda: [("socket", [{"tabs": []}])])
    monkeypatch.setattr(
        session,
        "tmux_state",
        lambda: {"base_index": 1, "pane_base_index": 1, "sessions": []},
    )
    monkeypatch.setattr(session, "tmux_client_targets", dict)
    monkeypatch.setattr(session, "collect_draft_targets", lambda *args: [])
    monkeypatch.setattr(session, "signal_drafts", lambda *args: {})
    monkeypatch.setattr(session, "pane_foreground_pid", lambda pane: None)
    return state_dir, state_file
