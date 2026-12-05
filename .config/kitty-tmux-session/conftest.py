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
