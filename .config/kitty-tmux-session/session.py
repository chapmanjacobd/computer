#!/usr/bin/env python3
"""Remember kitty tabs and tmux panes across restarts.

The saved state contains the layout (kitty tab order, cwd, tmux window/pane
layout) and the text currently at each shell prompt or the command line of the
foreground process.  Programs are never restarted: their command line is typed
into the fresh shell instead, so it can be edited or run by hand.

Drafts are gathered by sending SIGUSR1 to interactive fish shells.  The handler
in ~/.config/fish/conf.d/kitty-tmux-session.fish writes the commandline buffer
to $SESSION_DRAFT_FILE.  A file is only used when this run touched it, so a
stale draft from a previous shell on the same pty is never restored.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

SOCKET_PREFIX = "kitty-session"
HOME = str(Path.home())
STATE_DIR = Path(
    os.environ.get("SESSION_STATE_DIR")
    or Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    / "kitty-tmux-session"
)
RUNTIME_BASE = Path(
    os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/kitty-tmux-session-{os.getuid()}"
)
if "XDG_RUNTIME_DIR" in os.environ:
    DRAFT_BASE = RUNTIME_BASE / "kitty-tmux-session"
else:
    DRAFT_BASE = RUNTIME_BASE
DRAFT_DIR = Path(os.environ.get("SESSION_DRAFT_DIR") or DRAFT_BASE / "drafts")
STATE_FILE = STATE_DIR / "state.json"
MARKER_FILE = STATE_DIR / "last-restore.json"
RESTORING_FILE = STATE_DIR / "restoring"
LOCK_FILE = STATE_DIR / "lock"
BACKUP_LIMIT = 5
HOURLY_BACKUP_LIMIT = 24
SHELLS = {
    "fish",
    "bash",
    "zsh",
    "sh",
    "dash",
    "ksh",
    "mksh",
    "oksh",
    "yash",
    "elvish",
    "nu",
    "csh",
    "tcsh",
    "xonsh",
}

VERBOSE = 0


def log(level: int, message: str) -> None:
    if VERBOSE >= level:
        print(message, file=sys.stderr)


def run(
    args: list[str],
    *,
    input: bytes | None = None,
    timeout: float = 15,
    check: bool = True,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[bytes]:
    result = subprocess.run(
        args,
        input=input,
        capture_output=True,
        timeout=timeout,
        env=env,
        check=False,
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"{shlex.join(args)} failed ({result.returncode}): "
            f"{result.stderr.decode(errors='replace').strip()}"
        )
    return result


# ---------------------------------------------------------------------------
# tmux


def tmux(*args: str, check: bool = True) -> str:
    return run(["tmux", *args], check=check).stdout.decode().rstrip("\n")


def tmux_sessions() -> list[dict[str, Any]]:
    result = run(
        ["tmux", "list-sessions", "-F", "#{session_name}\t#{session_created}"],
        check=False,
    )
    if result.returncode != 0:
        return []
    sessions = []
    for line in result.stdout.decode().splitlines():
        if not line:
            continue
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        name, created = parts
        try:
            created_at = int(created)
        except ValueError:
            created_at = None
        sessions.append(
            {"name": name, "created": created_at, "windows": tmux_windows(name)}
        )
    return sessions


def tmux_server_pid() -> int | None:
    result = run(["tmux", "list-sessions", "-F", "#{pid}"], check=False)
    if result.returncode != 0:
        return None
    lines = result.stdout.decode().splitlines()
    if not lines:
        return None
    try:
        return int(lines[0])
    except ValueError:
        return None


def tmux_int_option(name: str, default: int = 0) -> int:
    try:
        return int(tmux("show-options", "-gv", name) or default)
    except (RuntimeError, ValueError):
        return default


def tmux_state() -> dict[str, Any]:
    return {
        "base_index": tmux_int_option("base-index"),
        "pane_base_index": tmux_int_option("pane-base-index"),
        "server_pid": tmux_server_pid(),
        "sessions": tmux_sessions(),
    }


def tmux_windows(session: str) -> list[dict[str, Any]]:
    raw = tmux(
        "list-windows",
        "-t",
        session,
        "-F",
        "#{window_index}\t#{window_name}\t#{window_active}\t#{window_layout}",
    )
    panes_by_window: dict[str, list[dict[str, Any]]] = {}
    raw_panes = tmux(
        "list-panes",
        "-s",
        "-t",
        session,
        "-F",
        "#{window_index}\t#{pane_index}\t#{pane_current_path}\t#{pane_active}\t#{pane_tty}\t#{pane_pid}",
    )
    for line in raw_panes.splitlines():
        index, pane_index, cwd, active, tty, shell_pid = line.split("\t", 5)
        panes_by_window.setdefault(index, []).append(
            {
                "index": int(pane_index),
                "cwd": cwd,
                "active": active == "1",
                "tty": tty,
                "shell_pid": int(shell_pid),
                "text": "",
                "running": False,
            }
        )
    windows = []
    for line in raw.splitlines():
        index, name, active, layout = line.split("\t", 3)
        windows.append(
            {
                "index": int(index),
                "name": name,
                "active": active == "1",
                "layout": layout,
                "panes": sorted(
                    panes_by_window.get(index, []), key=lambda p: p["index"]
                ),
            }
        )
    return sorted(windows, key=lambda w: w["index"])


def tmux_client_targets() -> dict[str, str]:
    """Map a client tty (which is the kitty pty) to session:window.pane."""
    result = run(
        ["tmux", "list-clients", "-F", "#{client_tty}\t#{client_session}"],
        check=False,
    )
    if result.returncode != 0:
        return {}
    targets: dict[str, str] = {}
    for line in result.stdout.decode().splitlines():
        try:
            tty, session = line.split("\t", 1)
        except ValueError:
            continue
        shown = run(
            [
                "tmux",
                "display-message",
                "-c",
                tty,
                "-p",
                "#{session_name}:#{window_index}.#{pane_index}",
            ],
            check=False,
        )
        if shown.returncode == 0:
            targets[tty] = shown.stdout.decode().strip()
        elif session:
            targets[tty] = session
    return targets


def tmux_target_exists(target: str) -> bool:
    if not target:
        return False
    return (
        run(
            ["tmux", "display-message", "-p", "-t", target, "#{pane_id}"],
            check=False,
        ).returncode
        == 0
    )


# ---------------------------------------------------------------------------
# processes and prompt text


def tty_of(pid: int) -> str | None:
    try:
        return os.readlink(f"/proc/{pid}/fd/0")
    except OSError:
        return None


def pane_foreground_pid(pane: dict[str, Any]) -> int | None:
    result = run(
        ["ps", "-o", "tpgid=", "-p", str(pane["shell_pid"])],
        check=False,
    )
    try:
        return int(result.stdout.decode().strip())
    except ValueError:
        return None


def comm_of(pid: int | None) -> str:
    if not pid:
        return ""
    try:
        return Path(f"/proc/{pid}/comm").read_text().strip()
    except OSError:
        return ""


def cmdline_of(pid: int) -> str:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return ""
    args = [part.decode(errors="replace") for part in raw.split(b"\0") if part]
    return shlex.join(args)


def is_shell(pid: int | None) -> bool:
    return comm_of(pid) in SHELLS


def draft_path(tty: str) -> Path:
    return DRAFT_DIR / ("draft-" + tty.lstrip("/").replace("/", "-"))


def handler_path(pid: int) -> Path:
    """The file an interactive fish writes after installing its USR1 handler."""
    return DRAFT_DIR / f"handler-{pid}"


def registered_tty(pid: int) -> str | None:
    try:
        return handler_path(pid).read_text().strip()
    except OSError:
        return None


def read_draft(tty: str) -> str | None:
    try:
        return draft_path(tty).read_text()
    except OSError:
        return None


def clear_draft(tty: str) -> None:
    try:
        draft_path(tty).unlink(missing_ok=True)
    except OSError:
        pass


def ensure_private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path, 0o700)


def signal_drafts(targets: list[tuple[int, str]]) -> dict[str, str]:
    """Ask each interactive fish on these ttys to write its current buffer."""
    to_signal: dict[int, str] = {}
    for pid, tty in targets:
        # A fish process only installs the SIGUSR1 handler when the conf.d
        # snippet registers this pid.  Non-interactive fish (scripts, -c)
        # inherit the environment but would die from the default action.
        if (
            tty
            and pid
            and comm_of(pid) == "fish"
            and registered_tty(pid) == tty
        ):
            to_signal[pid] = tty
    if not to_signal:
        return {}

    expected = set(to_signal.values())
    # Remove the old buffer first.  File timestamps are coarse (one kernel
    # tick, several milliseconds on some kernels), so an mtime comparison
    # cannot reliably tell a fresh write from a stale one.
    for tty in expected:
        clear_draft(tty)

    for pid in to_signal:
        try:
            os.kill(pid, signal.SIGUSR1)
        except OSError:
            pass

    deadline = time.monotonic() + 0.6
    while time.monotonic() < deadline:
        if all(draft_path(tty).exists() for tty in expected):
            break
        time.sleep(0.02)

    drafts = {}
    for tty in expected:
        try:
            path = draft_path(tty)
            if path.exists():
                drafts[tty] = path.read_text().removesuffix("\n")
        except OSError:
            pass
    return drafts


# ---------------------------------------------------------------------------
# kitty


def kitty_sockets() -> list[str]:
    names: set[str] = set()
    xdg = os.environ.get("XDG_RUNTIME_DIR")
    if xdg:
        for path in Path(xdg).glob(f"{SOCKET_PREFIX}-*"):
            names.add(str(path))
    env_socket = os.environ.get("KITTY_LISTEN_ON", "")
    if env_socket.startswith("unix:"):
        names.add(env_socket[len("unix:") :])
    return sorted(names)


def live_kitty() -> list[tuple[str, list[dict[str, Any]]]]:
    live = []
    for socket in kitty_sockets():
        data = kitty_ls(socket)
        if data:
            live.append((socket, data))
    return live


def kitty(
    socket: str,
    *args: str,
    input: bytes | None = None,
    check: bool = True,
) -> bytes:
    return run(
        ["kitty", "@", "--to", f"unix:{socket}", *args],
        input=input,
        check=check,
        timeout=20,
    ).stdout


def kitty_ls(socket: str) -> list[dict[str, Any]] | None:
    try:
        return json.loads(kitty(socket, "ls", "--output-format=json"))
    except (RuntimeError, json.JSONDecodeError):
        return None


def kitty_tab_is_blank(tab: dict[str, Any]) -> bool:
    windows = tab.get("windows") or []
    if not windows:
        return False
    targets = []
    for window in windows:
        foreground = (window.get("foreground_processes") or [{}])[0]
        pid = foreground.get("pid")
        if not pid or not is_shell(pid):
            return False
        tty = tty_of(window.get("pid") or 0)
        if not tty:
            return False
        targets.append((pid, tty))
    drafts = signal_drafts(targets)
    return all(drafts.get(tty) == "" for _, tty in targets)


def flatten_tabs(data: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [tab for os_window in data for tab in os_window.get("tabs") or []]


def kitty_state(
    sockets: list[str],
    tmux_map: dict[str, str],
    drafts: dict[str, str],
) -> dict[str, Any]:
    tabs: list[dict[str, Any]] = []
    active_index = 0
    focused = False
    for socket in sockets:
        data = kitty_ls(socket)
        if not data:
            continue
        for os_window in data:
            for tab in os_window.get("tabs") or []:
                windows = tab.get("windows") or []
                if not windows:
                    continue
                primary = next((w for w in windows if w.get("is_active")), windows[0])
                tty = tty_of(primary.get("pid") or 0)
                tmux_target = tmux_map.get(tty or "", "")
                text = ""
                running = False
                if not tmux_target:
                    foreground = (primary.get("foreground_processes") or [{}])[0]
                    pid = foreground.get("pid")
                    if is_shell(pid):
                        text = drafts.get(tty or "", "") if tty else ""
                    elif pid:
                        text = cmdline_of(pid)
                        running = True
                    else:
                        text = shlex.join(primary.get("cmdline") or [])
                        running = True
                tabs.append(
                    {
                        "title": tab.get("title", ""),
                        "cwd": primary.get("cwd", HOME),
                        "tmux": tmux_target,
                        "text": text,
                        "running": running,
                        "window_count": len(windows),
                    }
                )
                is_focused = bool(tab.get("is_focused"))
                if is_focused and not focused:
                    active_index = len(tabs) - 1
                    focused = True
                elif not focused and tab.get("is_active"):
                    active_index = len(tabs) - 1
    return {"tabs": tabs, "active_index": active_index}


def layout_key(tabs: list[dict[str, Any]]) -> list[tuple[str, str, int]]:
    return [
        (
            tab.get("tmux") or "",
            tab.get("cwd") or "",
            int(tab.get("window_count") or 1),
        )
        for tab in tabs
    ]


def kitty_layout_matches(socket: str, saved: list[dict[str, Any]]) -> bool:
    """Whether the open kitty tabs already are the saved tabs."""
    live = kitty_state([socket], tmux_client_targets(), {}).get("tabs") or []
    return layout_key(live) == layout_key(saved)


def collect_draft_targets(
    sessions: list[dict[str, Any]],
    sockets: list[str],
) -> list[tuple[int, str]]:
    targets: list[tuple[int, str]] = []
    for session in sessions:
        for window in session["windows"]:
            for pane in window["panes"]:
                pid = pane_foreground_pid(pane)
                if pid and is_shell(pid):
                    targets.append((pid, pane["tty"]))
    for socket in sockets:
        data = kitty_ls(socket)
        if not data:
            continue
        for tab in flatten_tabs(data):
            for window in tab.get("windows") or []:
                foreground = (window.get("foreground_processes") or [{}])[0]
                pid = foreground.get("pid")
                if pid is not None and is_shell(pid):
                    tty = tty_of(pid)
                    if tty:
                        targets.append((pid, tty))
    return targets


# ---------------------------------------------------------------------------
# layout history
#
# A save that shrinks the layout (a tmux window or kitty tab disappeared) is
# exactly the kind of change that can be an accident.  Before overwriting the
# state, keep the layout it replaced.  Only distinct shrinking steps create a
# backup, so ordinary typing and directory changes do not rotate the history
# away.


def backup_dir() -> Path:
    return STATE_DIR / "history"


def backup_files(kind: str | None = None) -> list[Path]:
    try:
        if kind == "shrink":
            paths = list(backup_dir().glob("state-*.json"))
        elif kind == "hourly":
            paths = list(backup_dir().glob("hourly-*.json"))
        elif kind is None:
            paths = [
                path
                for pattern in ("state-*.json", "hourly-*.json")
                for path in backup_dir().glob(pattern)
            ]
        else:
            return []
    except OSError:
        return []

    def sort_key(path: Path) -> tuple[int, str]:
        try:
            return path.stat().st_mtime_ns, path.name
        except OSError:
            return 0, path.name

    return sorted(paths, key=sort_key)


def read_state(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def write_state(path: Path, state: dict[str, Any]) -> None:
    ensure_private_dir(path.parent)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(state, indent=2) + "\n")
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)


def prune_backups(keep: int | None = None) -> None:
    def drop(files: list[Path], limit: int) -> None:
        stale = files if limit <= 0 else files[:-limit]
        for path in stale:
            try:
                path.unlink()
            except OSError:
                pass

    drop(backup_files("shrink"), BACKUP_LIMIT if keep is None else keep)
    drop(backup_files("hourly"), HOURLY_BACKUP_LIMIT)


def hourly_backup_exists(now: float) -> bool:
    stamp = time.strftime("%Y%m%d%H", time.localtime(now))
    return any(
        path.name.startswith(f"hourly-{stamp}-") for path in backup_files("hourly")
    )


def archive_state(
    state: dict[str, Any], *, kind: str = "shrink", now: float | None = None
) -> Path:
    """Keep a copy of a state that is about to be replaced."""
    digest = hashlib.sha256(
        json.dumps(layout_key(state.get("kitty", {}).get("tabs") or [])).encode()
    ).hexdigest()[:8]
    if kind == "hourly":
        when = time.time() if now is None else now
        stamp = time.strftime("%Y%m%d%H", time.localtime(when))
        name = f"hourly-{stamp}-{digest}.json"
    else:
        name = f"state-{time.time_ns()}-{digest}.json"
    target = backup_dir() / name
    write_state(target, state)
    prune_backups()
    return target


def load_backup(selector: str) -> dict[str, Any] | None:
    """Load a backup by `latest`, by 1-based position (1 is newest), or by name."""
    files = backup_files()
    if not files:
        return None
    if selector in {"latest", "newest"}:
        chosen = files[-1]
    elif selector.isdigit():
        position = int(selector)
        if not 1 <= position <= len(files):
            return None
        chosen = files[-position]
    else:
        chosen = next(
            (path for path in files if path.name == selector or path.stem == selector),
            None,
        )
        if chosen is None:
            return None
    return read_state(chosen)


def state_for_restore(backup: str | None) -> dict[str, Any] | None:
    """Pick the state to restore, keeping the one a backup restore replaces."""
    if not backup:
        return load_state()
    chosen = load_backup(backup)
    if not chosen:
        return None
    current = load_state()
    if (
        current
        and meaningful(current)
        and layout_hash(current) != layout_hash(chosen)
    ):
        archived = archive_state(current)
        log(1, f"kept the current layout in {archived} before restoring a backup")
    return chosen


# ---------------------------------------------------------------------------
# save


def tmux_panes(state: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        pane
        for session in state.get("tmux", {}).get("sessions") or []
        for window in session.get("windows") or []
        for pane in window.get("panes") or []
    ]


def kitty_pane_count(state: dict[str, Any]) -> int:
    return sum(
        int(tab.get("window_count") or 1)
        for tab in state.get("kitty", {}).get("tabs") or []
    )


def layout_counts(state: dict[str, Any]) -> tuple[int, int, int, int, int]:
    """How many kitty tabs/panes and tmux sessions/windows/panes the layout has."""
    tabs = state.get("kitty", {}).get("tabs") or []
    sessions = state.get("tmux", {}).get("sessions") or []
    return (
        len(tabs),
        kitty_pane_count(state),
        len(sessions),
        sum(len(session.get("windows") or []) for session in sessions),
        len(tmux_panes(state)),
    )


def layout_lost_entries(
    current: dict[str, Any], previous: dict[str, Any]
) -> bool:
    """Whether any part of the session got smaller, even if another part grew."""
    return any(
        now < before
        for now, before in zip(layout_counts(current), layout_counts(previous))
    )


def tmux_server_replaced(current: dict[str, Any], previous: dict[str, Any]) -> bool:
    """Whether the tmux server or a named session was replaced.

    A kill-server followed by a quick recreate can have the same number of
    windows, so the layout counts alone would miss it.
    """
    current_tmux = current.get("tmux") or {}
    previous_tmux = previous.get("tmux") or {}
    current_pid = current_tmux.get("server_pid")
    previous_pid = previous_tmux.get("server_pid")
    if (
        current_pid is not None
        and previous_pid is not None
        and current_pid != previous_pid
    ):
        return True

    def created_by_name(state: dict[str, Any]) -> dict[str, Any]:
        return {
            session["name"]: session["created"]
            for session in (state.get("tmux") or {}).get("sessions") or []
            if session.get("name") and session.get("created") is not None
        }

    current_created = created_by_name(current)
    return any(
        name in current_created and current_created[name] != created
        for name, created in created_by_name(previous).items()
    )


def meaningful(state: dict[str, Any]) -> bool:
    tabs = state.get("kitty", {}).get("tabs") or []
    if len(tabs) > 1:
        return True
    if any(
        tab.get("text") or tab.get("tmux") or tab.get("cwd") != HOME for tab in tabs
    ):
        return True
    panes = tmux_panes(state)
    if len(panes) > 1:
        return True
    return any(pane.get("text") or pane.get("cwd") != HOME for pane in panes)


def session_size(state: dict[str, Any]) -> int:
    return kitty_pane_count(state) + len(tmux_panes(state))


def is_single_kitty_pane(state: dict[str, Any]) -> bool:
    tabs = state.get("kitty", {}).get("tabs") or []
    return (
        len(tabs) == 1
        and int(tabs[0].get("window_count") or 1) == 1
        and not (state.get("tmux", {}).get("sessions") or [])
    )


def should_keep_previous(
    current: dict[str, Any], previous: dict[str, Any] | None, force: bool
) -> bool:
    if force or not previous:
        return False
    if is_single_kitty_pane(current) and session_size(previous) > session_size(current):
        # A lone fresh kitty tab is usually just the starter window.  Do not
        # forget a larger saved layout because the login snapshot ran early.
        return True
    return not meaningful(current) and meaningful(previous)


def layout_hash(state: dict[str, Any]) -> str:
    layout = {
        "kitty": state.get("kitty") or {},
        "tmux": state.get("tmux") or {},
    }
    return hashlib.sha256(json.dumps(layout, sort_keys=True).encode()).hexdigest()


def boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return ""


def saved_tmux_is_live(state: dict[str, Any]) -> bool:
    for session in state.get("tmux", {}).get("sessions") or []:
        name = session.get("name")
        if not name:
            continue
        if (
            run(
                ["tmux", "has-session", "-t", f"={name}"], check=False
            ).returncode
            != 0
        ):
            return False
    return True


def already_restored(state: dict[str, Any]) -> bool:
    """Whether this exact state was restored already in this boot and is live."""
    try:
        marker = json.loads(MARKER_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        return False
    if marker.get("boot_id") != boot_id():
        return False
    if marker.get("hash") != layout_hash(state):
        return False
    if not saved_tmux_is_live(state):
        return False
    tabs = state.get("kitty", {}).get("tabs") or []
    if not tabs:
        return True
    return any(
        kitty_layout_matches(socket, tabs) for socket, _ in live_kitty()
    )


def save_state(force: bool = False) -> int:
    sockets = kitty_sockets()
    tmux_info = tmux_state()
    sessions = tmux_info["sessions"]
    tmux_map = tmux_client_targets()

    if not sockets and not sessions:
        log(1, "nothing live to save; keeping previous state")
        return 0
    if RESTORING_FILE.exists() and time.time() - RESTORING_FILE.stat().st_mtime < 120:
        log(1, "restore in progress; not saving")
        return 0

    live_sockets = [socket for socket, _ in live_kitty()]
    targets = collect_draft_targets(sessions, live_sockets)
    drafts = signal_drafts(targets)

    for session in sessions:
        for window in session["windows"]:
            for pane in window["panes"]:
                pid = pane_foreground_pid(pane)
                if pid and is_shell(pid):
                    pane["text"] = drafts.get(pane["tty"], "")
                elif pid:
                    pane["text"] = cmdline_of(pid)
                    pane["running"] = True

    kitty_part = kitty_state(live_sockets, tmux_map, drafts)
    previous = load_state()
    if not kitty_part.get("tabs") and previous:
        # Kitty is closed (or every socket is stale) but tmux lives on.  Keep
        # the last kitty layout rather than forgetting it because no window is
        # currently controllable.
        kitty_part = previous.get("kitty", {"tabs": [], "active_index": 0})

    now = time.time()
    state = {
        "saved_at": int(now),
        "kitty": kitty_part,
        "tmux": tmux_info,
    }

    if should_keep_previous(state, previous, force):
        log(1, "live layout is smaller than the saved one; keeping it (use --force)")
        return 0

    if previous and meaningful(previous):
        shrank = layout_lost_entries(state, previous)
        replaced = tmux_server_replaced(state, previous)
        if shrank or replaced:
            backup = archive_state(previous)
            reason = (
                "layout shrank from "
                f"{session_size(previous)} to {session_size(state)} shells"
                if shrank
                else "tmux server was replaced"
            )
            log(0, f"{reason}; kept the previous layout in {backup}")

        layout_changed = layout_hash(state) != layout_hash(previous)
        if layout_changed and not hourly_backup_exists(now):
            backup = archive_state(previous, kind="hourly", now=now)
            log(1, f"kept the previous layout for this hour in {backup}")

    write_state(STATE_FILE, state)
    log(
        1,
        f"saved {len(kitty_part['tabs'])} kitty tabs, "
        f"{len(sessions)} tmux sessions to {STATE_FILE}",
    )
    return 0


def load_state() -> dict[str, Any] | None:
    return read_state(STATE_FILE)


# ---------------------------------------------------------------------------
# restore


def usable_cwd(path: str | None) -> str:
    return path if path and Path(path).is_dir() else HOME


def restore_tmux(tmux_part: dict[str, Any]) -> dict[tuple[str, int, int], int]:
    """Recreate tmux sessions.

    Returns a map from each saved (session, window, pane) triple to the pane
    index it actually received.  tmux inserts a split at pane-base + 1, so a
    saved layout with gaps is compacted; callers must use this map for paste
    and active-pane targets.
    """
    sessions = tmux_part.get("sessions") or []
    if not sessions:
        return {}

    pane_map: dict[tuple[str, int, int], int] = {}
    for session in sessions:
        name = session.get("name")
        windows = session.get("windows") or []
        if not name or not windows:
            continue
        if run(["tmux", "has-session", "-t", f"={name}"], check=False).returncode == 0:
            log(1, f"tmux session {name} already exists; leaving it alone")
            continue
        first = windows[0]
        first_index = int(first["index"])
        first_panes = sorted(first.get("panes") or [], key=lambda p: p["index"])
        first_cwd = usable_cwd(first_panes[0]["cwd"]) if first_panes else HOME
        run(
            [
                "tmux",
                "new-session",
                "-d",
                "-s",
                name,
                "-c",
                first_cwd,
                "-n",
                first.get("name", "shell"),
            ]
        )
        # new-session uses whatever base-index the live server has, which may
        # differ from the saved value.  Read the indices it actually created
        # rather than assuming they match the state.
        live_first_index = int(
            tmux("list-windows", "-t", name, "-F", "#{window_index}").splitlines()[0]
        )
        live_pane_base = int(
            tmux(
                "list-panes",
                "-t",
                f"{name}:{live_first_index}",
                "-F",
                "#{pane_index}",
            ).splitlines()[0]
        )
        if first_index != live_first_index:
            # Move the first saved window to its original index so later
            # targets match.
            run(
                [
                    "tmux",
                    "move-window",
                    "-s",
                    f"{name}:{live_first_index}",
                    "-t",
                    f"{name}:{first_index}",
                ]
            )
        for window in windows:
            index = int(window["index"])
            panes = sorted(window.get("panes") or [], key=lambda p: p["index"])
            if not panes:
                continue
            if window is not first:
                run(
                    [
                        "tmux",
                        "new-window",
                        "-d",
                        "-t",
                        f"{name}:{index}",
                        "-c",
                        usable_cwd(panes[0]["cwd"]),
                        "-n",
                        window.get("name", "shell"),
                    ]
                )
            # Splitting the base pane inserts each new pane at index
            # pane-base + 1, so create the saved panes in reverse order.  This
            # keeps order and content aligned even when the saved indices have
            # gaps; the actual indices are read back below.
            for pane in reversed(panes[1:]):
                run(
                    [
                        "tmux",
                        "split-window",
                        "-d",
                        "-t",
                        f"{name}:{index}.{live_pane_base}",
                        "-c",
                        usable_cwd(pane["cwd"]),
                    ]
                )
                run(["tmux", "select-layout", "-t", f"{name}:{index}", "tiled"])
            layout = window.get("layout")
            if layout:
                run(
                    ["tmux", "select-layout", "-t", f"{name}:{index}", layout],
                    check=False,
                )
            actual_indices = sorted(
                int(line)
                for line in tmux(
                    "list-panes",
                    "-t",
                    f"{name}:{index}",
                    "-F",
                    "#{pane_index}",
                ).splitlines()
                if line
            )
            for pane, actual_index in zip(panes, actual_indices):
                pane_map[(name, index, int(pane["index"]))] = actual_index
            active_pane = next((p for p in panes if p.get("active")), panes[0])
            active_index = pane_map.get(
                (name, index, int(active_pane["index"])),
                int(active_pane["index"]),
            )
            run(
                [
                    "tmux",
                    "select-pane",
                    "-t",
                    f"{name}:{index}.{active_index}",
                ],
                check=False,
            )
        active_window = next((w for w in windows if w.get("active")), first)
        run(
            [
                "tmux",
                "select-window",
                "-t",
                f"{name}:{active_window['index']}",
            ],
            check=False,
        )
        log(1, f"restored tmux session {name} with {len(windows)} windows")
    return pane_map


def wait_for_tmux_paste(target: str, timeout: float = 5) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = run(
            ["tmux", "display-message", "-p", "-t", target, "#{bracket_paste_flag}"],
            check=False,
        )
        if result.returncode != 0:
            return False
        if result.stdout.strip() == b"1":
            return True
        time.sleep(0.02)
    return False


def paste_tmux_text(
    tmux_part: dict[str, Any], pane_map: dict[tuple[str, int, int], int]
) -> None:
    pasted = 0
    for session in tmux_part.get("sessions") or []:
        name = session.get("name")
        for window in session.get("windows") or []:
            for pane in window.get("panes") or []:
                key = (name, int(window["index"]), int(pane["index"]))
                actual_index = pane_map.get(key)
                text = pane.get("text") or ""
                if actual_index is None or not text:
                    continue
                target = f"{name}:{window['index']}.{actual_index}"
                if not wait_for_tmux_paste(target):
                    log(
                        0,
                        f"{target} is not ready for bracketed paste; leaving saved text unpasted",
                    )
                    continue
                loaded = run(
                    ["tmux", "load-buffer", "-b", "session-restore", "-"],
                    input=text.encode(),
                    check=False,
                )
                if loaded.returncode != 0:
                    continue
                run(
                    [
                        "tmux",
                        "paste-buffer",
                        "-p",
                        "-r",
                        "-d",
                        "-b",
                        "session-restore",
                        "-t",
                        target,
                    ],
                    check=False,
                )
                pasted += 1
    if pasted:
        log(1, f"typed command text into {pasted} tmux panes")


def remap_tmux_target(
    target: str, pane_map: dict[tuple[str, int, int], int]
) -> str:
    """Point a saved session:window.pane target at the pane that now holds it."""
    session, separator, rest = target.partition(":")
    if not separator or "." not in rest:
        return target
    window, _, pane = rest.partition(".")
    try:
        window_index = int(window)
        pane_index = int(pane)
    except ValueError:
        return target
    actual_index = pane_map.get((session, window_index, pane_index))
    if actual_index is None or actual_index == pane_index:
        return target
    return f"{session}:{window_index}.{actual_index}"


def wait_for_kitty(
    known: set[str], timeout: float = 20
) -> list[tuple[str, list[dict[str, Any]]]]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        live = [item for item in live_kitty() if item[0] not in known]
        if live:
            return live
        time.sleep(0.2)
    return []


def choose_kitty(
    live: list[tuple[str, list[dict[str, Any]]]], auto: bool
) -> tuple[str, list[dict[str, Any]]] | None:
    if not live:
        return None
    if auto:
        for socket, data in live:
            tabs = flatten_tabs(data)
            if len(tabs) == 1 and kitty_tab_is_blank(tabs[0]):
                return socket, data
    return live[0]


def restore_kitty(
    kitty_part: dict[str, Any],
    auto: bool,
    force: bool,
    pane_map: dict[tuple[str, int, int], int] | None = None,
) -> bool:
    tabs = kitty_part.get("tabs") or []
    pane_map = pane_map or {}
    if not tabs:
        return True

    live = live_kitty()
    if not live:
        log(1, "no live kitty socket; launching kitty")
        try:
            subprocess.Popen(
                ["kitty", "--detach"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=os.environ,
            )
        except OSError as error:
            print(f"could not launch kitty: {error}", file=sys.stderr)
            return False
        live = wait_for_kitty(set(), timeout=20)
        if not live:
            print("could not launch kitty", file=sys.stderr)
            return False

    chosen = choose_kitty(live, auto)
    if not chosen:
        print("could not talk to kitty", file=sys.stderr)
        return False
    socket, data = chosen
    existing = flatten_tabs(data)
    if existing and not force and kitty_layout_matches(socket, tabs):
        if not any(tab.get("text") for tab in tabs):
            log(1, "kitty already matches the saved layout")
            return True
        # A fresh starter tab at $HOME matches a saved single-tab layout, but
        # the saved prompt text was never pasted.  Fall through so the text is
        # restored (the single blank tab is replaced below).
        log(1, "kitty layout matches; restoring the saved prompt text")
    replace_existing = force or not existing
    if not replace_existing and len(existing) == 1 and kitty_tab_is_blank(existing[0]):
        replace_existing = True
    if existing and not replace_existing:
        print(
            "kitty already has tabs; not touching them (pass --force to replace)",
            file=sys.stderr,
        )
        return False

    created_windows: list[tuple[int, str]] = []
    for tab in tabs:
        target = tab.get("tmux") or ""
        if target:
            target = remap_tmux_target(target, pane_map)
        if target and not tmux_target_exists(target):
            target = ""
        cwd = usable_cwd(tab.get("cwd"))
        args = ["launch", "--type=tab", f"--cwd={cwd}"]
        if target:
            args += ["--", "tmux", "attach", "-t", target]
        output = kitty(socket, *args, check=False)
        try:
            window_id = int(output.decode().strip())
        except ValueError:
            window_id = 0
        if window_id:
            created_windows.append(
                (window_id, "" if target else (tab.get("text") or ""))
            )
        else:
            log(1, f"could not launch kitty tab for {cwd}")

    if not created_windows:
        return False

    time.sleep(0.4)
    for window_id, text in created_windows:
        if not text:
            continue
        kitty(
            socket,
            "send-text",
            "--match",
            f"id:{window_id}",
            "--stdin",
            "--bracketed-paste=enable",
            input=text.encode(),
            check=False,
        )

    if replace_existing:
        for tab in existing:
            kitty(socket, "close-tab", "--match", f"id:{tab['id']}", check=False)

    time.sleep(0.1)
    data = kitty_ls(socket) or []
    tab_by_window = {
        window["id"]: tab["id"]
        for tab in flatten_tabs(data)
        for window in tab.get("windows") or []
    }
    created_tab_ids = [
        tab_by_window[window_id]
        for window_id, _ in created_windows
        if window_id in tab_by_window
    ]
    active_index = int(kitty_part.get("active_index") or 0)
    if created_tab_ids:
        active_index = min(active_index, len(created_tab_ids) - 1)
        kitty(
            socket,
            "focus-tab",
            "--match",
            f"id:{created_tab_ids[active_index]}",
            check=False,
        )
    log(1, f"restored {len(created_windows)} kitty tabs")
    return True


def fallback_tmux_tab(tmux_part: dict[str, Any]) -> dict[str, Any] | None:
    """A tab for the first saved tmux pane, used when no kitty state exists."""
    for session in tmux_part.get("sessions") or []:
        windows = session.get("windows") or []
        if not windows:
            continue
        window = next((w for w in windows if w.get("active")), windows[0])
        panes = window.get("panes") or []
        if not panes:
            continue
        pane = next((p for p in panes if p.get("active")), panes[0])
        return {
            "title": "",
            "cwd": usable_cwd(pane.get("cwd")),
            "tmux": f"{session['name']}:{window['index']}.{pane['index']}",
            "text": "",
            "running": False,
            "window_count": 1,
        }
    return None


def restore(force: bool = False, auto: bool = False, backup: str | None = None) -> int:
    state = state_for_restore(backup)
    if backup and not state:
        print(
            f"no backup layout matches {backup!r}; run session.status to list them",
            file=sys.stderr,
        )
        return 1
    if not state:
        log(1, "no saved state")
        return 0

    if not force and already_restored(state):
        log(1, "this state was already restored")
        return 0

    ensure_private_dir(STATE_DIR)
    RESTORING_FILE.write_text(str(os.getpid()))
    try:
        pane_map = restore_tmux(state.get("tmux") or {})
        if pane_map:
            paste_tmux_text(state.get("tmux") or {}, pane_map)
        kitty_part = dict(state.get("kitty") or {})
        if not kitty_part.get("tabs"):
            fallback = fallback_tmux_tab(state.get("tmux") or {})
            if fallback:
                kitty_part = {"tabs": [fallback], "active_index": 0}
        ok = restore_kitty(
            kitty_part, auto=auto, force=force, pane_map=pane_map
        )
        if not ok:
            return 1
        marker = MARKER_FILE
        marker.write_text(
            json.dumps(
                {
                    "hash": layout_hash(state),
                    "boot_id": boot_id(),
                    "restored_at": int(time.time()),
                },
                indent=2,
            )
            + "\n"
        )
        os.chmod(marker, 0o600)
        return 0
    finally:
        try:
            RESTORING_FILE.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# command line


def main(argv: list[str] | None = None) -> int:
    global VERBOSE
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(subparser: argparse.ArgumentParser) -> None:
        subparser.add_argument("-v", "--verbose", action="count", default=0)
        subparser.add_argument("-q", "--quiet", action="store_true")

    save_parser = sub.add_parser("save", help="snapshot the current layout")
    add_common(save_parser)
    save_parser.add_argument(
        "--force",
        action="store_true",
        help="overwrite even an empty-looking layout",
    )

    restore_parser = sub.add_parser("restore", help="recreate the saved layout")
    add_common(restore_parser)
    restore_parser.add_argument(
        "--auto", action="store_true", help="be careful when run at login"
    )
    restore_parser.add_argument(
        "--force",
        action="store_true",
        help="replace whatever kitty has open",
    )
    restore_parser.add_argument(
        "--backup",
        metavar="N|latest",
        help="restore a backup layout listed by session.status instead of the latest one",
    )

    status_parser = sub.add_parser("status", help="show what is saved")
    add_common(status_parser)

    args = parser.parse_args(argv)
    VERBOSE = 0 if getattr(args, "quiet", False) else args.verbose

    ensure_private_dir(STATE_DIR)
    ensure_private_dir(DRAFT_DIR)

    with open(LOCK_FILE, "w") as lock:
        os.chmod(LOCK_FILE, 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.command == "save":
            return save_state(force=args.force)
        if args.command == "restore":
            return restore(force=args.force, auto=args.auto, backup=args.backup)
        state = load_state()
        if not state:
            print("no saved state")
        else:
            tabs = state.get("kitty", {}).get("tabs") or []
            sessions = state.get("tmux", {}).get("sessions") or []
            saved = time.strftime(
                "%Y-%m-%d %H:%M:%S", time.localtime(state.get("saved_at", 0))
            )
            print(f"saved {saved}")
            print(f"kitty tabs: {len(tabs)}")
            for index, tab in enumerate(tabs):
                mark = (
                    "*" if index == state.get("kitty", {}).get("active_index") else " "
                )
                details = ""
                if tab.get("tmux"):
                    details += f" -> {tab['tmux']}"
                if tab.get("running"):
                    details += " (running)"
                panes = int(tab.get("window_count") or 1)
                if panes > 1:
                    details += f" ({panes} kitty panes)"
                print(f" {mark} {tab.get('cwd')}{details}")
            print(f"tmux sessions: {len(sessions)}")
            for session in sessions:
                windows = session.get("windows") or []
                panes = sum(len(window.get("panes") or []) for window in windows)
                print(f"  {session['name']}: {len(windows)} windows, {panes} panes")
        backups = backup_files()
        if backups:
            print(
                f"backups: {len(backups)} (restore one with session.restore --backup N)"
            )
            for position, path in enumerate(reversed(backups), start=1):
                backup = read_state(path)
                if not backup:
                    continue
                saved_at = backup.get("saved_at")
                if not saved_at:
                    try:
                        saved_at = int(path.stat().st_mtime)
                    except OSError:
                        saved_at = 0
                when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(saved_at)))
                backup_tabs = backup.get("kitty", {}).get("tabs") or []
                backup_sessions = backup.get("tmux", {}).get("sessions") or []
                kind = " [hourly]" if path.name.startswith("hourly-") else ""
                print(
                    f" {position}. saved {when}: "
                    f"{len(backup_tabs)} kitty tabs, "
                    f"{len(backup_sessions)} tmux sessions{kind}"
                )
                for session in backup_sessions:
                    windows = session.get("windows") or []
                    parts = []
                    for window in windows:
                        cwds = sorted(
                            {
                                pane.get("cwd")
                                for pane in window.get("panes") or []
                                if pane.get("cwd")
                            }
                        )
                        label = f"{window.get('index')}:{window.get('name') or '?'}"
                        if cwds:
                            label += f" {', '.join(cwds)}"
                        parts.append(label)
                    detail = "; ".join(parts) if parts else "(no windows)"
                    print(f"    {session['name']}: {detail}")
        return 0 if state or backups else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
