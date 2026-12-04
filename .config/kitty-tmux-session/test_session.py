import json
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import session


def make_state(tabs: list[dict], sessions: list[dict] | None = None) -> dict:
    return {"kitty": {"tabs": tabs}, "tmux": {"sessions": sessions or []}}


def tmux_pane(cwd: str, *, index: int = 1, active: bool = True) -> dict:
    return {
        "index": index,
        "cwd": cwd,
        "active": active,
        "text": "",
        "running": False,
    }


def test_single_empty_home_shell_is_not_worth_saving(monkeypatch) -> None:
    monkeypatch.setattr(session, "HOME", "/home/someone")
    state = make_state([{"cwd": "/home/someone", "text": "", "tmux": ""}])
    assert not session.meaningful(state)


def test_a_shell_in_another_directory_is_worth_saving() -> None:
    state = make_state([{"cwd": "/tmp/project", "text": "", "tmux": ""}])
    assert session.meaningful(state)


def test_a_draft_or_tmux_client_is_worth_saving(monkeypatch) -> None:
    monkeypatch.setattr(session, "HOME", "/home/someone")
    assert session.meaningful(
        make_state([{"cwd": "/home/someone", "text": "make test", "tmux": ""}])
    )
    assert session.meaningful(
        make_state([{"cwd": "/home/someone", "text": "", "tmux": "work:1.1"}])
    )


def test_a_tmux_session_with_a_real_pane_is_worth_saving() -> None:
    state = make_state(
        [], [{"name": "work", "windows": [{"panes": [tmux_pane("/tmp")]}]}]
    )
    assert session.meaningful(state)


def test_a_lone_blank_tmux_pane_at_home_is_not_worth_saving(monkeypatch) -> None:
    monkeypatch.setattr(session, "HOME", "/home/someone")
    state = make_state(
        [],
        [{"name": "work", "windows": [{"panes": [tmux_pane("/home/someone")]}]}],
    )
    assert not session.meaningful(state)


def test_a_single_kitty_pane_does_not_replace_a_larger_saved_session(
    monkeypatch,
) -> None:
    monkeypatch.setattr(session, "HOME", "/home/someone")
    current = make_state(
        [{"cwd": "/home/someone", "text": "make test", "tmux": "", "window_count": 1}]
    )
    previous = make_state(
        [
            {"cwd": "/tmp/a", "text": "", "tmux": "", "window_count": 1},
            {"cwd": "/tmp/b", "text": "", "tmux": "", "window_count": 1},
        ]
    )
    assert session.should_keep_previous(current, previous, force=False)
    assert not session.should_keep_previous(current, previous, force=True)


def test_a_single_kitty_pane_replaces_an_equally_small_saved_session(
    monkeypatch,
) -> None:
    monkeypatch.setattr(session, "HOME", "/home/someone")
    tab = {"cwd": "/home/someone", "text": "", "tmux": "", "window_count": 1}
    current = make_state([tab])
    previous = make_state([dict(tab)])
    assert not session.should_keep_previous(current, previous, force=False)


def test_a_single_kitty_pane_with_a_tmux_session_is_not_sparse() -> None:
    current = make_state(
        [{"cwd": "/home/someone", "text": "", "tmux": "", "window_count": 1}],
        [{"name": "work", "windows": [{"panes": [tmux_pane("/tmp")]}]}],
    )
    previous = make_state(
        [
            {"cwd": "/tmp/a", "text": "", "tmux": "", "window_count": 1},
            {"cwd": "/tmp/b", "text": "", "tmux": "", "window_count": 1},
        ]
    )
    assert not session.should_keep_previous(current, previous, force=False)


def test_draft_file_name_matches_the_fish_handler() -> None:
    # The fish handler strips the leading / and replaces / with -.
    assert session.draft_path("/dev/pts/12") == (session.DRAFT_DIR / "draft-dev-pts-12")


def test_kitty_tab_with_a_draft_is_not_blank(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(session, "DRAFT_DIR", tmp_path)
    tty = "/dev/pts/7"
    session.draft_path(tty).write_text("git commit\n")
    monkeypatch.setattr(session, "tty_of", lambda pid: tty)
    monkeypatch.setattr(session, "is_shell", lambda pid: True)
    tab = {
        "pid": 123,
        "windows": [{"pid": 123, "foreground_processes": [{"pid": 123}]}],
    }

    assert not session.kitty_tab_is_blank(tab)


def test_kitty_tab_without_a_draft_is_blank(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(session, "DRAFT_DIR", tmp_path)
    tty = "/dev/pts/7"
    session.draft_path(tty).write_text("")
    monkeypatch.setattr(session, "tty_of", lambda pid: tty)
    monkeypatch.setattr(session, "is_shell", lambda pid: True)
    tab = {
        "pid": 123,
        "windows": [{"pid": 123, "foreground_processes": [{"pid": 123}]}],
    }

    assert session.kitty_tab_is_blank(tab)


def test_signal_drafts_reads_the_buffer_written_after_the_signal(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr(session, "DRAFT_DIR", tmp_path)
    monkeypatch.setattr(session, "comm_of", lambda pid: "fish")
    session.handler_path(123).write_text("/dev/pts/9\n")
    path = session.draft_path("/dev/pts/9")

    def fake_kill(pid, sig):
        assert (pid, sig) == (123, session.signal.SIGUSR1)
        path.write_text("echo hello\n")

    monkeypatch.setattr(session.os, "kill", fake_kill)

    assert session.signal_drafts([(123, "/dev/pts/9")]) == {"/dev/pts/9": "echo hello"}


def test_signal_drafts_does_not_signal_a_non_fish_shell(monkeypatch) -> None:
    monkeypatch.setattr(session, "comm_of", lambda pid: "bash")
    monkeypatch.setattr(
        session.os, "kill", lambda *args: pytest.fail("sent a signal to bash")
    )

    assert session.signal_drafts([(123, "/dev/pts/9")]) == {}


def test_signal_drafts_does_not_signal_fish_without_the_handler(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr(session, "DRAFT_DIR", tmp_path)
    monkeypatch.setattr(session, "comm_of", lambda pid: "fish")
    monkeypatch.setattr(
        session.os, "kill", lambda *args: pytest.fail("signalled a fish script")
    )

    # A fish script inherits SESSION_DRAFT_FILE but never registers a handler.
    assert session.signal_drafts([(123, "/dev/pts/9")]) == {}


def test_signal_drafts_ignores_a_handler_for_another_tty(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr(session, "DRAFT_DIR", tmp_path)
    monkeypatch.setattr(session, "comm_of", lambda pid: "fish")
    session.handler_path(123).write_text("/dev/pts/8\n")
    monkeypatch.setattr(
        session.os, "kill", lambda *args: pytest.fail("signalled the wrong fish")
    )

    assert session.signal_drafts([(123, "/dev/pts/9")]) == {}


def test_signal_drafts_discards_a_draft_from_before_the_signal(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr(session, "DRAFT_DIR", tmp_path)
    monkeypatch.setattr(session, "comm_of", lambda pid: "fish")
    session.handler_path(123).write_text("/dev/pts/9\n")
    path = session.draft_path("/dev/pts/9")
    path.write_text("stale command\n")
    monkeypatch.setattr(session.os, "kill", lambda *args: None)
    clock = [0.0]

    def ticking_clock() -> float:
        clock[0] += 0.1
        return clock[0]

    monkeypatch.setattr(session.time, "monotonic", ticking_clock)
    monkeypatch.setattr(session.time, "sleep", lambda seconds: None)

    assert session.signal_drafts([(123, "/dev/pts/9")]) == {}
    assert not path.exists()


def test_kitty_sockets_use_the_runtime_dir(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.delenv("KITTY_LISTEN_ON", raising=False)
    live = tmp_path / "kitty-session-10"
    live.write_text("")
    (tmp_path / "unrelated").write_text("")

    monkeypatch.setenv("KITTY_LISTEN_ON", f"unix:{live}")
    assert session.kitty_sockets() == [str(live)]


def test_ensure_private_dir_creates_a_private_directory(tmp_path) -> None:
    path = tmp_path / "state"
    path.mkdir(mode=0o755)

    session.ensure_private_dir(path)

    assert stat.S_IMODE(path.stat().st_mode) == 0o700


def test_live_kitty_excludes_sockets_that_do_not_answer(monkeypatch) -> None:
    data = [{"tabs": []}]
    monkeypatch.setattr(session, "kitty_sockets", lambda: ["stale", "live"])
    monkeypatch.setattr(
        session, "kitty_ls", lambda socket: data if socket == "live" else None
    )
    assert session.live_kitty() == [("live", data)]


def test_layout_hash_ignores_the_snapshot_time_but_not_the_layout() -> None:
    first = make_state([{"cwd": "/tmp/a", "text": "", "tmux": ""}])
    first["saved_at"] = 1
    first["hostname"] = "one"
    second = make_state([{"cwd": "/tmp/a", "text": "", "tmux": ""}])
    second["saved_at"] = 2
    second["hostname"] = "two"
    assert session.layout_hash(first) == session.layout_hash(second)

    second["kitty"]["tabs"][0]["cwd"] = "/tmp/b"
    assert session.layout_hash(first) != session.layout_hash(second)


def test_save_keeps_a_larger_state_when_only_one_kitty_pane_is_live(
    monkeypatch, tmp_path
) -> None:
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    previous = make_state(
        [
            {"cwd": "/tmp/a", "text": "", "tmux": "", "window_count": 1},
            {"cwd": "/tmp/b", "text": "", "tmux": "", "window_count": 1},
        ]
    )
    state_file = state_dir / "state.json"
    state_file.write_text(json.dumps(previous))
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
    monkeypatch.setattr(
        session,
        "kitty_state",
        lambda *args: {
            "tabs": [
                {
                    "cwd": session.HOME,
                    "text": "make test",
                    "tmux": "",
                    "window_count": 1,
                }
            ],
            "active_index": 0,
        },
    )

    assert session.save_state() == 0

    assert json.loads(state_file.read_text()) == previous


def test_kitty_layout_matches_ignores_prompt_text(monkeypatch) -> None:
    tab = {"tmux": "", "cwd": "/tmp", "window_count": 1}
    monkeypatch.setattr(
        session,
        "kitty_state",
        lambda *args, **kwargs: {"tabs": [dict(tab)], "active_index": 0},
    )
    monkeypatch.setattr(session, "tmux_client_targets", dict)
    saved = [dict(tab, text="make test", running=True)]
    assert session.kitty_layout_matches("socket", saved)

    assert not session.kitty_layout_matches("socket", [dict(tab, cwd="/var")])


def test_fallback_tab_attaches_to_the_active_tmux_pane() -> None:
    tmux = {
        "sessions": [
            {
                "name": "work",
                "windows": [
                    {
                        "index": 1,
                        "active": False,
                        "panes": [{"index": 1, "active": True, "cwd": "/tmp"}],
                    },
                    {
                        "index": 2,
                        "active": True,
                        "panes": [
                            {"index": 1, "active": False, "cwd": "/usr"},
                            {"index": 2, "active": True, "cwd": "/var"},
                        ],
                    },
                ],
            }
        ]
    }
    tab = session.fallback_tmux_tab(tmux)
    assert tab is not None
    assert tab["tmux"] == "work:2.2"
    assert tab["cwd"] == "/var"


@pytest.fixture
def tmux_environment(monkeypatch, tmp_path):
    if shutil.which("tmux") is None:
        pytest.skip("tmux is not installed")
    (tmp_path / "tmux").mkdir()
    config = tmp_path / "config/tmux/tmux.conf"
    config.parent.mkdir(parents=True)
    config.write_text(
        "set -g base-index 1\nset -g pane-base-index 1\nset -g renumber-windows off\n"
    )
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("TMUX_TMPDIR", str(tmp_path / "tmux"))
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.delenv("TMUX_PANE", raising=False)
    monkeypatch.setattr(session, "HOME", str(tmp_path))
    yield tmp_path
    subprocess.run(["tmux", "kill-server"], check=False, capture_output=True)


def test_restore_tmux_keeps_a_gapped_first_window_index(tmux_environment) -> None:
    saved = {
        "base_index": 1,
        "pane_base_index": 1,
        "sessions": [
            {
                "name": "work",
                "windows": [
                    {
                        "index": 2,
                        "name": "two",
                        "active": True,
                        "panes": [tmux_pane("/tmp")],
                    },
                    {
                        "index": 3,
                        "name": "three",
                        "active": False,
                        "panes": [tmux_pane("/var")],
                    },
                ],
            }
        ],
    }

    created = session.restore_tmux(saved)

    assert created == {("work", 2, 1): 1, ("work", 3, 1): 1}
    assert (
        session.tmux("display-message", "-p", "-t", "work:2.1", "#{pane_current_path}")
        == "/tmp"
    )
    assert (
        session.tmux("display-message", "-p", "-t", "work:3.1", "#{pane_current_path}")
        == "/var"
    )


def test_restore_tmux_maps_a_gapped_pane_to_its_actual_index(
    tmux_environment,
) -> None:
    saved = {
        "base_index": 1,
        "pane_base_index": 1,
        "sessions": [
            {
                "name": "work",
                "windows": [
                    {
                        "index": 1,
                        "name": "one",
                        "active": True,
                        "panes": [
                            {"index": 1, "active": False, "cwd": "/tmp"},
                            {"index": 3, "active": True, "cwd": "/var"},
                        ],
                    }
                ],
            }
        ],
    }

    created = session.restore_tmux(saved)

    assert created == {("work", 1, 1): 1, ("work", 1, 3): 2}
    assert (
        session.tmux("display-message", "-p", "-t", "work:1.2", "#{pane_current_path}")
        == "/var"
    )
    assert session.tmux("list-panes", "-t", "work:1", "-F", "#{pane_index}") == "1\n2"
    assert session.tmux("display-message", "-p", "-t", "work:1.2", "#{pane_active}") == "1"


def test_restore_tmux_uses_the_live_base_index(tmux_stock_environment) -> None:
    saved = {
        "base_index": 1,
        "pane_base_index": 1,
        "sessions": [
            {
                "name": "work",
                "windows": [
                    {
                        "index": 2,
                        "name": "two",
                        "active": True,
                        "panes": [tmux_pane("/tmp")],
                    },
                    {
                        "index": 3,
                        "name": "three",
                        "active": False,
                        "panes": [tmux_pane("/var")],
                    },
                ],
            }
        ],
    }

    created = session.restore_tmux(saved)

    assert created == {("work", 2, 1): 0, ("work", 3, 1): 0}
    assert (
        session.tmux("display-message", "-p", "-t", "work:2.0", "#{pane_current_path}")
        == "/tmp"
    )
    assert (
        session.tmux("display-message", "-p", "-t", "work:3.0", "#{pane_current_path}")
        == "/var"
    )


@pytest.fixture
def tmux_stock_environment(monkeypatch, tmp_path):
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
    subprocess.run(["tmux", "kill-server"], check=False, capture_output=True)


def test_restore_tmux_starts_a_server_with_stock_numbering(
    tmux_stock_environment,
) -> None:
    saved = {
        "base_index": 0,
        "pane_base_index": 0,
        "sessions": [
            {
                "name": "work",
                "windows": [
                    {
                        "index": 0,
                        "name": "zero",
                        "active": True,
                        "panes": [tmux_pane("/tmp", index=0)],
                    },
                ],
            }
        ],
    }

    created = session.restore_tmux(saved)

    assert created == {("work", 0, 0): 0}
    assert (
        session.tmux(
            "display-message", "-p", "-t", "work:0.0", "#{pane_current_path}"
        )
        == "/tmp"
    )


def test_remap_tmux_target_uses_the_actual_pane_index() -> None:
    pane_map = {("work", 1, 3): 2}

    assert session.remap_tmux_target("work:1.3", pane_map) == "work:1.2"
    assert session.remap_tmux_target("work:1.1", pane_map) == "work:1.1"
    assert session.remap_tmux_target("work", pane_map) == "work"


def test_paste_tmux_text_targets_the_actual_pane(monkeypatch) -> None:
    calls: list[list[str]] = []

    def fake_run(args, **kwargs):
        calls.append(args)

        class Result:
            returncode = 0
            stdout = b""
            stderr = b""

        return Result()

    monkeypatch.setattr(session, "run", fake_run)
    tmux_part = {
        "sessions": [
            {
                "name": "work",
                "windows": [
                    {
                        "index": 1,
                        "panes": [
                            {"index": 1, "text": ""},
                            {"index": 3, "text": "make test"},
                        ],
                    }
                ],
            }
        ]
    }

    session.paste_tmux_text(tmux_part, {("work", 1, 1): 1, ("work", 1, 3): 2})

    paste_calls = [call for call in calls if "paste-buffer" in call]
    assert paste_calls == [
        [
            "tmux",
            "paste-buffer",
            "-p",
            "-r",
            "-d",
            "-b",
            "session-restore",
            "-t",
            "work:1.2",
        ]
    ]


def test_restore_kitty_pastes_text_when_a_blank_tab_matches_the_layout(
    monkeypatch,
) -> None:
    data = [
        {
            "tabs": [
                {
                    "id": 10,
                    "is_focused": True,
                    "is_active": True,
                    "title": "",
                    "windows": [{"id": 100, "pid": 123}],
                }
            ]
        }
    ]
    saved = [{"cwd": "/tmp", "text": "make test", "tmux": "", "window_count": 1}]
    calls: list[tuple[tuple[str, ...], bytes | None]] = []

    def fake_kitty(socket, *args, input=None, check=True):
        calls.append((args, input))
        if args and args[0] == "launch":
            return b"42\n"
        return b""

    monkeypatch.setattr(session, "live_kitty", lambda: [("socket", data)])
    monkeypatch.setattr(session, "kitty_layout_matches", lambda socket, tabs: True)
    monkeypatch.setattr(session, "kitty_tab_is_blank", lambda tab: True)
    monkeypatch.setattr(session, "kitty", fake_kitty)
    monkeypatch.setattr(
        session,
        "kitty_ls",
        lambda socket: [{"tabs": [{"id": 11, "windows": [{"id": 42}]}]}],
    )
    monkeypatch.setattr(session.time, "sleep", lambda seconds: None)

    assert session.restore_kitty(
        {"tabs": saved, "active_index": 0}, auto=True, force=False
    )
    assert any(
        args[0] == "send-text" and payload == b"make test"
        for args, payload in calls
    )


def test_restore_kitty_attaches_to_the_mapped_tmux_pane(monkeypatch) -> None:
    data = [
        {
            "tabs": [
                {
                    "id": 10,
                    "is_focused": True,
                    "is_active": True,
                    "title": "",
                    "windows": [{"id": 100, "pid": 123}],
                }
            ]
        }
    ]
    calls: list[tuple[str, ...]] = []

    def fake_kitty(socket, *args, input=None, check=True):
        calls.append(args)
        if args and args[0] == "launch":
            return b"42\n"
        return b""

    monkeypatch.setattr(session, "live_kitty", lambda: [("socket", data)])
    monkeypatch.setattr(session, "tmux_target_exists", lambda target: True)
    monkeypatch.setattr(session, "kitty", fake_kitty)
    monkeypatch.setattr(
        session,
        "kitty_ls",
        lambda socket: [{"tabs": [{"id": 11, "windows": [{"id": 42}]}]}],
    )
    monkeypatch.setattr(session.time, "sleep", lambda seconds: None)

    saved = [{"cwd": "/tmp", "text": "", "tmux": "work:1.3", "window_count": 1}]
    assert session.restore_kitty(
        {"tabs": saved, "active_index": 0},
        auto=False,
        force=True,
        pane_map={("work", 1, 3): 2},
    )
    assert any(
        args
        == (
            "launch",
            "--type=tab",
            "--cwd=/tmp",
            "--",
            "tmux",
            "attach",
            "-t",
            "work:1.2",
        )
        for args in calls
    )


def test_restore_kitty_leaves_a_matching_layout_without_saved_text(
    monkeypatch,
) -> None:
    data = [
        {
            "tabs": [
                {
                    "id": 10,
                    "is_focused": True,
                    "is_active": True,
                    "title": "",
                    "windows": [{"id": 100, "pid": 123}],
                }
            ]
        }
    ]
    calls: list[tuple[str, ...]] = []

    def fake_kitty(socket, *args, **kwargs):
        calls.append(args)
        return b""

    monkeypatch.setattr(session, "live_kitty", lambda: [("socket", data)])
    monkeypatch.setattr(session, "kitty_layout_matches", lambda socket, tabs: True)
    monkeypatch.setattr(session, "kitty_tab_is_blank", lambda tab: True)
    monkeypatch.setattr(session, "kitty", fake_kitty)

    saved = [{"cwd": "/tmp", "text": "", "tmux": "", "window_count": 1}]
    assert session.restore_kitty(
        {"tabs": saved, "active_index": 0}, auto=True, force=False
    )
    assert calls == []


def test_saved_tmux_is_live_requires_each_saved_session(monkeypatch) -> None:
    class Result:
        returncode = 1

    monkeypatch.setattr(session, "run", lambda *args, **kwargs: Result())
    state = make_state([], [{"name": "work", "windows": []}])

    assert not session.saved_tmux_is_live(state)


def test_already_restored_requires_the_same_boot_and_live_layout(
    monkeypatch, tmp_path
) -> None:
    state = make_state([{"cwd": "/tmp", "text": "", "tmux": ""}])
    marker = tmp_path / "last-restore.json"
    marker.write_text(
        json.dumps({"hash": session.layout_hash(state), "boot_id": "boot-a"})
    )
    monkeypatch.setattr(session, "MARKER_FILE", marker)
    monkeypatch.setattr(session, "boot_id", lambda: "boot-a")
    monkeypatch.setattr(session, "live_kitty", lambda: [("socket", [])])
    monkeypatch.setattr(session, "kitty_layout_matches", lambda socket, tabs: True)

    assert session.already_restored(state)

    monkeypatch.setattr(session, "boot_id", lambda: "boot-b")
    assert not session.already_restored(state)

    monkeypatch.setattr(session, "boot_id", lambda: "boot-a")
    monkeypatch.setattr(session, "kitty_layout_matches", lambda socket, tabs: False)
    assert not session.already_restored(state)

    monkeypatch.setattr(session, "kitty_layout_matches", lambda socket, tabs: True)
    monkeypatch.setattr(session, "live_kitty", list)
    assert not session.already_restored(state)
