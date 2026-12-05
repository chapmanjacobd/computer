import json
import shlex
import stat
import subprocess
import time
from pathlib import Path

import pytest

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


def kitty_tab(
    cwd: str,
    *,
    text: str = "",
    tmux: str = "",
    window_count: int = 1,
) -> dict:
    return {
        "cwd": cwd,
        "text": text,
        "tmux": tmux,
        "window_count": window_count,
    }


def tmux_session(name: str, window_count: int, *, created: int | None = None) -> dict:
    session = {
        "name": name,
        "windows": [
            {"index": index, "name": "shell", "panes": [tmux_pane("/tmp")]}
            for index in range(1, window_count + 1)
        ],
    }
    if created is not None:
        session["created"] = created
    return session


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
    monkeypatch.setattr(session, "signal_drafts", lambda targets: {tty: ""})
    tab = {
        "pid": 123,
        "windows": [{"pid": 123, "foreground_processes": [{"pid": 123}]}],
    }

    assert session.kitty_tab_is_blank(tab)


@pytest.mark.parametrize(
    "drafts", [{"/dev/pts/7": "new typing"}, {}, {"/dev/pts/7": " "}]
)
def test_restore_kitty_preserves_typing_after_an_empty_snapshot(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, drafts: dict[str, str]
) -> None:
    monkeypatch.setattr(session, "DRAFT_DIR", tmp_path)
    session.draft_path("/dev/pts/7").write_text("")
    monkeypatch.setattr(session, "tty_of", lambda pid: "/dev/pts/7")
    monkeypatch.setattr(session, "is_shell", lambda pid: True)
    monkeypatch.setattr(session, "signal_drafts", lambda targets: drafts)
    data = [
        {
            "tabs": [
                {
                    "id": 10,
                    "windows": [{"pid": 123, "foreground_processes": [{"pid": 123}]}],
                }
            ]
        }
    ]
    monkeypatch.setattr(session, "live_kitty", lambda: [("socket", data)])
    monkeypatch.setattr(session, "kitty_layout_matches", lambda *args: False)

    def unexpected_kitty(*args: object, **kwargs: object) -> bytes:
        raise AssertionError("restore must leave the occupied tab alone")

    monkeypatch.setattr(session, "kitty", unexpected_kitty)
    assert not session.restore_kitty(
        {"tabs": [{"cwd": "/tmp", "text": "saved draft"}]},
        auto=True,
        force=False,
    )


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


def test_save_archives_the_previous_layout_when_the_session_shrinks(
    monkeypatch: pytest.MonkeyPatch, save_environment: tuple[Path, Path]
) -> None:
    _, state_file = save_environment
    previous = make_state(
        [kitty_tab(f"/work/{index}") for index in range(4)],
        [tmux_session("work", 5)],
    )
    state_file.write_text(json.dumps(previous))
    monkeypatch.setattr(
        session,
        "kitty_state",
        lambda *args: {
            "tabs": [kitty_tab(f"/work/{index}") for index in range(4)],
            "active_index": 0,
        },
    )
    monkeypatch.setattr(
        session,
        "tmux_state",
        lambda: {
            "base_index": 1,
            "pane_base_index": 1,
            "sessions": [tmux_session("work", 1)],
        },
    )

    assert session.save_state() == 0

    saved = json.loads(state_file.read_text())
    assert len(saved["tmux"]["sessions"][0]["windows"]) == 1
    backups = session.backup_files("shrink")
    assert len(backups) == 1
    assert json.loads(backups[0].read_text()) == previous
    assert stat.S_IMODE(backups[0].stat().st_mode) == 0o600


def test_save_archives_the_previous_layout_when_one_part_shrinks_as_another_grows(
    monkeypatch: pytest.MonkeyPatch, save_environment: tuple[Path, Path]
) -> None:
    _, state_file = save_environment
    previous = make_state(
        [kitty_tab("/work/a"), kitty_tab("/work/b")],
        [tmux_session("work", 1)],
    )
    state_file.write_text(json.dumps(previous))
    monkeypatch.setattr(
        session,
        "kitty_state",
        lambda *args: {
            "tabs": [
                kitty_tab("/work/a"),
                kitty_tab("/work/b"),
                kitty_tab("/work/c"),
            ],
            "active_index": 0,
        },
    )

    assert session.save_state() == 0

    saved = json.loads(state_file.read_text())
    assert len(saved["kitty"]["tabs"]) == 3
    assert saved["tmux"]["sessions"] == []
    backups = session.backup_files("shrink")
    assert len(backups) == 1
    assert json.loads(backups[0].read_text()) == previous


def test_save_does_not_archive_a_layout_that_did_not_shrink(
    monkeypatch: pytest.MonkeyPatch, save_environment: tuple[Path, Path]
) -> None:
    _, state_file = save_environment
    monkeypatch.setattr(session, "hourly_backup_exists", lambda now: True)
    previous = make_state(
        [kitty_tab(f"/work/{index}", text="old") for index in range(4)]
    )
    state_file.write_text(json.dumps(previous))
    monkeypatch.setattr(
        session,
        "kitty_state",
        lambda *args: {
            "tabs": [kitty_tab(f"/work/{index}", text="new") for index in range(4)],
            "active_index": 0,
        },
    )

    assert session.save_state() == 0

    assert session.backup_files("shrink") == []
    saved = json.loads(state_file.read_text())
    assert saved["kitty"]["tabs"][0]["text"] == "new"


@pytest.mark.parametrize(
    ("previous_pid", "current_pid", "previous_created", "current_created"),
    [
        (100, 200, 10, 10),
        (100, 100, 10, 20),
    ],
)
def test_save_archives_when_the_tmux_server_is_replaced(
    monkeypatch: pytest.MonkeyPatch,
    save_environment: tuple[Path, Path],
    previous_pid: int,
    current_pid: int,
    previous_created: int,
    current_created: int,
) -> None:
    _, state_file = save_environment
    previous = make_state(
        [kitty_tab("/work")],
        [tmux_session("phone", 2, created=previous_created)],
    )
    previous["tmux"]["server_pid"] = previous_pid
    state_file.write_text(json.dumps(previous))
    monkeypatch.setattr(
        session,
        "kitty_state",
        lambda *args: {"tabs": [kitty_tab("/work")], "active_index": 0},
    )
    monkeypatch.setattr(
        session,
        "tmux_state",
        lambda: {
            "base_index": 1,
            "pane_base_index": 1,
            "server_pid": current_pid,
            "sessions": [tmux_session("phone", 2, created=current_created)],
        },
    )

    assert session.save_state() == 0

    backups = session.backup_files("shrink")
    assert len(backups) == 1
    assert json.loads(backups[0].read_text()) == previous


def test_save_snapshots_the_previous_layout_once_per_hour(
    monkeypatch: pytest.MonkeyPatch, save_environment: tuple[Path, Path]
) -> None:
    _, state_file = save_environment
    previous = make_state([kitty_tab("/work/a")])
    state_file.write_text(json.dumps(previous))
    now = 1796480000.0
    monkeypatch.setattr(session.time, "time", lambda: now)
    monkeypatch.setattr(
        session,
        "tmux_state",
        lambda: {
            "base_index": 1,
            "pane_base_index": 1,
            "server_pid": None,
            "sessions": [],
        },
    )

    def kitty_state(cwd: str) -> dict:
        return {"tabs": [kitty_tab(cwd)], "active_index": 0}

    monkeypatch.setattr(session, "kitty_state", lambda *args: kitty_state("/work/b"))
    assert session.save_state() == 0
    hourly = session.backup_files("hourly")
    assert len(hourly) == 1
    assert json.loads(hourly[0].read_text()) == previous

    monkeypatch.setattr(session, "kitty_state", lambda *args: kitty_state("/work/c"))
    assert session.save_state() == 0
    assert len(session.backup_files("hourly")) == 1

    monkeypatch.setattr(session.time, "time", lambda: now + 3600)
    monkeypatch.setattr(session, "kitty_state", lambda *args: kitty_state("/work/d"))
    assert session.save_state() == 0
    assert len(session.backup_files("hourly")) == 2


def test_tmux_state_records_server_pid_and_session_created(
    tmux_environment: Path,
) -> None:
    session.tmux("new-session", "-d", "-s", "work")

    state = session.tmux_state()

    assert isinstance(state["server_pid"], int)
    assert state["sessions"][0]["created"] > 0


def test_backup_history_keeps_only_the_newest_entries(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(session, "STATE_DIR", tmp_path)
    monkeypatch.setattr(session, "BACKUP_LIMIT", 3)

    for window_count in range(1, 6):
        session.archive_state(
            make_state([kitty_tab("/tmp", window_count=window_count)])
        )

    backups = session.backup_files()
    assert len(backups) == 3
    assert [
        json.loads(path.read_text())["kitty"]["tabs"][0]["window_count"]
        for path in backups
    ] == [3, 4, 5]


def test_hourly_backups_are_pruned_separately(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(session, "STATE_DIR", tmp_path)
    monkeypatch.setattr(session, "HOURLY_BACKUP_LIMIT", 2)
    start = 1796480000.0
    for hour in range(3):
        session.archive_state(
            make_state([kitty_tab(f"/work/{hour}")]),
            kind="hourly",
            now=start + hour * 3600,
        )
    shrink = session.archive_state(make_state([kitty_tab("/work/shrink")]))

    hourly = session.backup_files("hourly")
    assert [
        json.loads(path.read_text())["kitty"]["tabs"][0]["cwd"] for path in hourly
    ] == ["/work/1", "/work/2"]
    assert session.backup_files("shrink") == [shrink]


def test_backups_are_selected_by_number_with_one_as_the_newest(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(session, "STATE_DIR", tmp_path)

    for window_count in (1, 2, 3):
        state = make_state([kitty_tab("/tmp", window_count=window_count)])
        state["saved_at"] = window_count
        session.archive_state(state)

    assert session.load_backup("latest")["saved_at"] == 3
    assert session.load_backup("1")["saved_at"] == 3
    assert session.load_backup("2")["saved_at"] == 2
    assert session.load_backup("9") is None

    oldest = session.backup_files()[0]
    assert session.load_backup(oldest.name)["saved_at"] == 1


def test_restoring_a_backup_keeps_the_state_it_replaces(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state_file = tmp_path / "state.json"
    monkeypatch.setattr(session, "STATE_DIR", tmp_path)
    monkeypatch.setattr(session, "STATE_FILE", state_file)
    current = make_state([kitty_tab("/work/tiny")])
    current["saved_at"] = 2
    state_file.write_text(json.dumps(current))
    older = make_state([kitty_tab("/work/a"), kitty_tab("/work/b")])
    older["saved_at"] = 1
    session.archive_state(older)

    chosen = session.state_for_restore("latest")

    assert chosen == older
    backups = session.backup_files()
    assert len(backups) == 2
    assert json.loads(backups[-1].read_text()) == current


def test_status_still_lists_backups_when_the_main_state_is_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state_file = tmp_path / "state.json"
    monkeypatch.setattr(session, "STATE_DIR", tmp_path)
    monkeypatch.setattr(session, "STATE_FILE", state_file)
    monkeypatch.setattr(session, "LOCK_FILE", tmp_path / "lock")
    monkeypatch.setattr(session, "DRAFT_DIR", tmp_path / "drafts")
    previous = make_state([kitty_tab("/work")], [tmux_session("work", 2)])
    previous["saved_at"] = 1796480000
    session.archive_state(previous)

    assert session.main(["status"]) == 0

    output = capsys.readouterr().out
    assert "no saved state" in output
    assert "backups: 1" in output
    assert "1 kitty tabs, 1 tmux sessions" in output


def test_status_lists_backup_windows_and_cwds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state_file = tmp_path / "state.json"
    monkeypatch.setattr(session, "STATE_DIR", tmp_path)
    monkeypatch.setattr(session, "STATE_FILE", state_file)
    monkeypatch.setattr(session, "LOCK_FILE", tmp_path / "lock")
    monkeypatch.setattr(session, "DRAFT_DIR", tmp_path / "drafts")
    previous = make_state(
        [kitty_tab("/work")],
        [
            {
                "name": "phone",
                "created": 100,
                "windows": [
                    {"index": 1, "name": "logs", "panes": [tmux_pane("/var/log")]},
                    {"index": 2, "name": "edit", "panes": [tmux_pane("/work")]},
                ],
            }
        ],
    )
    previous["saved_at"] = 1796480000
    session.archive_state(previous)

    assert session.main(["status"]) == 0

    output = capsys.readouterr().out
    assert "phone: 1:logs /var/log; 2:edit /work" in output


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


@pytest.mark.parametrize("pane_count", [6, 12])
def test_restore_tmux_restores_many_panes_in_a_small_window(
    tmux_stock_environment: Path,
    pane_count: int,
) -> None:
    session.tmux("new-session", "-d", "-s", "source", "-x", "80", "-y", "24")
    session.tmux("set-option", "-g", "default-size", "80x24")
    for _ in range(pane_count - 1):
        session.tmux("split-window", "-d", "-t", "source:0.0")
        session.tmux("select-layout", "-t", "source:0", "tiled")
    layout = session.tmux("list-windows", "-t", "source", "-F", "#{window_layout}")
    directories = [tmux_stock_environment / str(index) for index in range(pane_count)]
    for directory in directories:
        directory.mkdir()
    saved = {
        "sessions": [
            {
                "name": "work",
                "windows": [
                    {
                        "index": 0,
                        "layout": layout,
                        "panes": [
                            tmux_pane(str(path), index=index)
                            for index, path in enumerate(directories)
                        ],
                    }
                ],
            }
        ]
    }

    session.restore_tmux(saved)

    assert session.tmux(
        "list-panes", "-t", "work:0", "-F", "#{pane_current_path}"
    ).splitlines() == [str(path) for path in directories]


def test_paste_tmux_text_waits_for_a_slow_shell_and_preserves_a_multiline_draft(
    tmux_stock_environment: Path,
) -> None:
    dump = tmux_stock_environment / "buffer"
    executed = tmux_stock_environment / "executed"
    rc = tmux_stock_environment / "bashrc"
    binding = r'"\C-x\C-g":printf %s "$READLINE_LINE" > ' + shlex.quote(str(dump))
    rc.write_text(
        "bind 'set enable-bracketed-paste on'\nbind -x " + shlex.quote(binding) + "\n"
    )
    command = f"sleep 0.4; exec bash --noprofile --rcfile {shlex.quote(str(rc))} -i"
    session.tmux("new-session", "-d", "-s", "work", command)
    text = f"printf executed > {shlex.quote(str(executed))}\nstill editing"
    saved = {
        "sessions": [
            {
                "name": "work",
                "windows": [{"index": 0, "panes": [{"index": 0, "text": text}]}],
            }
        ]
    }

    session.paste_tmux_text(saved, {("work", 0, 0): 0})

    time.sleep(0.5)
    session.tmux("send-keys", "-t", "work:0.0", "C-x", "C-g")
    deadline = time.monotonic() + 3
    while not dump.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not executed.exists()
    assert dump.read_text() == text


def test_paste_tmux_text_skips_a_shell_without_bracketed_paste(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = iter(range(100))
    monkeypatch.setattr(session.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(session.time, "sleep", lambda seconds: None)

    def fake_run(
        args: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        if "load-buffer" in args or "paste-buffer" in args:
            pytest.fail("must not send draft text to an unready shell")
        return subprocess.CompletedProcess(args, 0, stdout=b"0\n", stderr=b"")

    monkeypatch.setattr(session, "run", fake_run)
    saved = {
        "sessions": [
            {
                "name": "work",
                "windows": [{"index": 0, "panes": [{"index": 0, "text": "draft"}]}],
            }
        ]
    }
    session.paste_tmux_text(saved, {("work", 0, 0): 0})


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
            stdout = b"1\n"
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
