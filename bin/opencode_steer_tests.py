#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for opencode.steer."""

from __future__ import annotations

import os
import pty
import select
import shutil
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("opencode.steer")

pytestmark = pytest.mark.skipif(
    shutil.which("tmux") is None or shutil.which("jq") is None,
    reason="tmux and jq are required to test opencode.steer",
)

FAKE_OPENCODE = """#!/usr/bin/env bash
set -u

case "${1:-}" in
    api)
        path=${3:-}
        session_id=${path##*/}
        state=$(cat "$FAKE_OPENCODE_STATE_DIR/$session_id" 2>/dev/null || true)
        case "$state" in
            busy)
                printf '{"data":{"time":{"busy":1}}}\\n'
                ;;
            idle)
                printf '{"data":{"time":{"busy":1,"idle":2},"outcome":"succeeded"}}\\n'
                ;;
            *)
                exit 1
                ;;
        esac
        exit 0
        ;;
    mini)
        printf '%s\\0' "$@" > "$FAKE_OPENCODE_MINI_LOG"
        if [ -n "${FAKE_OPENCODE_MINI_EXIT:-}" ]; then
            exit "$FAKE_OPENCODE_MINI_EXIT"
        fi
        session_id=
        previous=
        for arg in "$@"; do
            if [ "$previous" = --session ]; then
                session_id=$arg
            fi
            case "$arg" in
                --session=*) session_id=${arg#--session=} ;;
            esac
            previous=$arg
        done
        state_file="$FAKE_OPENCODE_STATE_DIR/$session_id"
        printf 'busy\\n' > "$state_file"
        sleep 0.3
        printf 'idle\\n' > "$state_file"
        stty raw -echo
        count=0
        while [ "$count" -lt 2 ]; do
            IFS= read -r -n 1 ch || true
            if [ -n "$ch" ] && [ "$(printf '%d' "'$ch")" = 3 ]; then
                count=$((count + 1))
            fi
        done
        stty sane
        exit 0
        ;;
esac
exit 2
"""


@pytest.fixture
def fake_opencode(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[Path, Path, Path]:
    """Create a fake opencode command and return bin directory, state, log."""
    directory = tmp_path_factory.mktemp("fake-opencode-steer")
    state_dir = directory / "state"
    state_dir.mkdir()
    log = directory / "mini.log"
    path = directory / "opencode"
    path.write_text(FAKE_OPENCODE)
    path.chmod(0o755)
    return directory, state_dir, log


def run_steer_in_pty(
    *,
    cwd: Path,
    env: dict[str, str],
    args: list[str],
    timeout: float = 15,
) -> tuple[int, str]:
    """Run opencode.steer attached to a pty and return (exit code, output)."""
    pid, master = pty.fork()
    if pid == 0:
        try:
            os.chdir(cwd)
            os.execve(str(SCRIPT), [str(SCRIPT), *args], env)
        except OSError as error:  # pragma: no cover - only on exec failure
            os.write(2, f"{error!r}\n".encode())
            os._exit(127)

    output = bytearray()
    started = time.monotonic()
    status: int | None = None
    try:
        while time.monotonic() - started < timeout:
            ready, _, _ = select.select([master], [], [], 0.1)
            if ready:
                try:
                    chunk = os.read(master, 65536)
                except OSError:
                    break
                if not chunk:
                    break
                output.extend(chunk)
                continue
            waited, raw_status = os.waitpid(pid, os.WNOHANG)
            if waited:
                status = raw_status
                break
        if status is None:
            waited, raw_status = os.waitpid(pid, os.WNOHANG)
            if waited:
                status = raw_status
            else:
                os.kill(pid, 9)
                _, status = os.waitpid(pid, 0)
                raise AssertionError("opencode.steer did not exit in time")
        return os.waitstatus_to_exitcode(status), output.decode(errors="replace")
    finally:
        os.close(master)


def test_prompt_is_passed_and_session_auto_exits(
    tmp_path: Path, fake_opencode: tuple[Path, Path, Path]
) -> None:
    bin_dir, state_dir, log = fake_opencode
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "FAKE_OPENCODE_STATE_DIR": str(state_dir),
        "FAKE_OPENCODE_MINI_LOG": str(log),
        "TERM": "xterm-256color",
    }
    env.pop("TMUX", None)
    env.pop("TMUX_PANE", None)

    code, output = run_steer_in_pty(
        cwd=tmp_path,
        env=env,
        args=[
            "do the thing",
            "--",
            "opencode",
            "mini",
            "--model",
            "test/model",
        ],
    )

    assert code == 0, output
    args = [item.decode() for item in log.read_bytes().split(b"\0") if item]
    assert args[:4] == ["mini", "--model", "test/model", "--session"]
    assert args[4].startswith("ses")
    assert args[-2:] == ["--prompt", "do the thing"]


def test_existing_session_is_not_replaced(
    tmp_path: Path, fake_opencode: tuple[Path, Path, Path]
) -> None:
    bin_dir, state_dir, log = fake_opencode
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "FAKE_OPENCODE_STATE_DIR": str(state_dir),
        "FAKE_OPENCODE_MINI_LOG": str(log),
        "TERM": "xterm-256color",
    }
    env.pop("TMUX", None)
    env.pop("TMUX_PANE", None)

    code, output = run_steer_in_pty(
        cwd=tmp_path,
        env=env,
        args=[
            "follow up",
            "--",
            "opencode",
            "mini",
            "--session",
            "ses_existing",
        ],
    )

    assert code == 0, output
    args = [item.decode() for item in log.read_bytes().split(b"\0") if item]
    assert args.count("--session") == 1
    assert args[args.index("--session") + 1] == "ses_existing"
    assert args[-2:] == ["--prompt", "follow up"]


def test_agent_failure_status_is_returned(
    tmp_path: Path, fake_opencode: tuple[Path, Path, Path]
) -> None:
    bin_dir, state_dir, log = fake_opencode
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "FAKE_OPENCODE_STATE_DIR": str(state_dir),
        "FAKE_OPENCODE_MINI_LOG": str(log),
        "FAKE_OPENCODE_MINI_EXIT": "7",
        "TERM": "xterm-256color",
    }
    env.pop("TMUX", None)
    env.pop("TMUX_PANE", None)

    code, output = run_steer_in_pty(
        cwd=tmp_path,
        env=env,
        args=["fail", "--", "opencode", "mini"],
    )

    assert code == 7, output
