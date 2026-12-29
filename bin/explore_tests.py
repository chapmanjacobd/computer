#!/usr/bin/env pytest
"""Tests for explore."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def explore(load_script):
    return load_script("explore", "explore_mod")


def test_build_playlist_sorts_directory_files(explore, tmp_path: Path) -> None:
    directory = tmp_path / "files"
    directory.mkdir()
    (directory / "b.txt").write_text("b")
    (directory / ".a.txt").write_text("a")
    (directory / "a file.txt").write_text("a")
    (directory / "subdir").mkdir()
    (directory / "subdir" / "nested.txt").write_text("nested")

    result = explore.build_playlist([str(directory)])

    assert [path.name for path in result] == [".a.txt", "a file.txt", "b.txt"]
    assert all(path.is_absolute() for path in result)


def test_build_playlist_groups_by_frequency_then_natural_name(
    explore, tmp_path: Path
) -> None:
    directory = tmp_path / "files"
    directory.mkdir()
    for name in (
        "image10.png",
        "image2.png",
        "image1.png",
        "notes10.txt",
        "notes2.txt",
        "clip.mp4",
    ):
        (directory / name).write_bytes(b"")

    result = explore.build_playlist([str(directory)])

    assert [path.name for path in result] == [
        "image1.png",
        "image2.png",
        "image10.png",
        "notes2.txt",
        "notes10.txt",
        "clip.mp4",
    ]


def test_build_playlist_breaks_type_count_ties_by_type_name(
    explore, tmp_path: Path
) -> None:
    directory = tmp_path / "files"
    directory.mkdir()
    for name in ("b.txt", "a.txt", "photo2.png", "photo1.png"):
        (directory / name).write_bytes(b"")

    result = explore.build_playlist([str(directory)])

    assert [path.name for path in result] == [
        "photo1.png",
        "photo2.png",
        "a.txt",
        "b.txt",
    ]


def test_build_playlist_keeps_explicit_file(explore, tmp_path: Path) -> None:
    target = tmp_path / "one.txt"
    target.write_text("one")

    assert explore.build_playlist([str(target)]) == [target.resolve()]


def test_build_playlist_rejects_missing_path(explore, tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        explore.build_playlist([str(tmp_path / "missing")])


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("notes.txt", "text"),
        ("README.md", "text"),
        ("report.pdf", "document"),
        ("book.epub", "document"),
        ("letter.docx", "office"),
        ("slides.odp", "office"),
        ("photo.png", "image"),
        ("clip.mp4", "video"),
        ("sound.flac", "audio"),
    ],
)
def test_classify_by_extension(
    explore, tmp_path: Path, filename: str, expected: str
) -> None:
    path = tmp_path / filename
    path.write_bytes(b"")

    assert explore.classify(path) == expected


def test_returncode_actions(explore) -> None:
    assert explore.action_from_returncode(0, "less") == "quit"
    assert explore.action_from_returncode(100, "less") == "delete"
    assert explore.action_from_returncode(107, "less") == "next"
    assert explore.action_from_returncode(112, "less") == "prev"


def test_lesskey_preserves_search_keys(explore) -> None:
    lines = [line.split()[0] for line in explore.LESSKEY.splitlines() if line]
    assert "n" not in lines
    assert "o" not in lines
    assert {r"\kx", r"\k^x", r"\kr", r"\kl"} <= set(lines)


def test_zathura_bindings_avoid_n_and_o(explore, tmp_path: Path) -> None:
    adapter = explore.ZathuraAdapter(tmp_path)

    config = (adapter.config_dir / "zathurarc").read_text()
    bindings = {
        line.split()[1]: line for line in config.splitlines() if line.startswith("map ")
    }

    assert set(bindings) == {"x", "<C-x>", "<Right>", "<Left>"}
    assert "delete" in bindings["x"] and "$DBUS" in bindings["x"]
    assert "next" in bindings["<Right>"]
    assert "prev" in bindings["<Left>"]


def _viewer(explore, monkeypatch, actions: list[str]) -> list[str]:
    pending = list(actions)
    shown: list[str] = []

    def fake_view(path: Path, kind: str) -> str:
        shown.append(path.name)
        return pending.pop(0) if pending else "quit"

    monkeypatch.setattr(explore, "view_text", fake_view)
    return shown


@pytest.fixture
def state_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    state = tmp_path / "state"
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return state


def _directory(tmp_path: Path, *names: str) -> Path:
    directory = tmp_path / "files"
    directory.mkdir()
    for name in names:
        (directory / name).write_text(name)
    return directory


def test_quit_keeps_file_pending_and_next_run_resumes_it(
    explore, monkeypatch, tmp_path: Path, state_home: Path
) -> None:
    directory = _directory(tmp_path, "a.txt", "b.txt")

    shown = _viewer(explore, monkeypatch, ["next", "quit"])
    assert explore.main([str(directory)]) == 0
    assert shown == ["a.txt", "b.txt"]

    shown = _viewer(explore, monkeypatch, ["next"])
    assert explore.main([str(directory)]) == 0
    assert shown == ["b.txt"]

    shown = _viewer(explore, monkeypatch, [])
    assert explore.main([str(directory)]) == 1
    assert shown == []


def test_new_file_before_saved_cursor_is_viewed_after_wrap(
    explore, monkeypatch, tmp_path: Path, state_home: Path
) -> None:
    directory = _directory(tmp_path, "b.txt", "c.txt")

    _viewer(explore, monkeypatch, ["next", "quit"])
    assert explore.main([str(directory)]) == 0
    (directory / "a.txt").write_text("a")

    shown = _viewer(explore, monkeypatch, ["next", "next"])
    assert explore.main([str(directory)]) == 0
    assert shown == ["c.txt", "a.txt"]


def test_state_is_under_xdg_state_home_with_relative_names(
    explore, monkeypatch, tmp_path: Path, state_home: Path
) -> None:
    directory = _directory(tmp_path, "a.txt", "b.txt")

    _viewer(explore, monkeypatch, ["next"])
    assert explore.main([str(directory)]) == 0

    paths = explore.Paths.for_root(directory)
    assert paths.dir.is_relative_to(state_home / "explore")
    assert paths.root_file.read_text().strip() == str(directory.resolve())
    assert paths.seen.read_text().splitlines() == ["a.txt"]


def test_reset_forgets_progress(
    explore, monkeypatch, tmp_path: Path, state_home: Path
) -> None:
    directory = _directory(tmp_path, "a.txt", "b.txt")

    _viewer(explore, monkeypatch, ["next", "next"])
    assert explore.main([str(directory)]) == 0
    assert explore.main([str(directory), "--reset"]) == 0

    shown = _viewer(explore, monkeypatch, ["quit"])
    assert explore.main([str(directory)]) == 0
    assert shown == ["a.txt"]


def test_delete_marks_removed_file_as_done(
    explore, monkeypatch, tmp_path: Path, state_home: Path
) -> None:
    directory = _directory(tmp_path, "a.txt", "b.txt", "c.txt")
    monkeypatch.setattr(
        explore,
        "trash_path",
        lambda path: bool(path.unlink()) or True,
    )

    shown = _viewer(explore, monkeypatch, ["delete", "next", "next"])
    assert explore.main([str(directory)]) == 0
    assert shown == ["a.txt", "b.txt", "c.txt"]
    assert not (directory / "a.txt").exists()
    assert explore.Paths.for_root(directory).seen.read_text().splitlines() == [
        "b.txt",
        "c.txt",
    ]

    shown = _viewer(explore, monkeypatch, ["quit"])
    assert explore.main([str(directory)]) == 1
    assert shown == []


def test_missing_seen_file_is_pruned(
    explore, monkeypatch, tmp_path: Path, state_home: Path
) -> None:
    directory = _directory(tmp_path, "a.txt", "b.txt")

    _viewer(explore, monkeypatch, ["next", "next"])
    assert explore.main([str(directory)]) == 0
    (directory / "a.txt").unlink()

    assert explore.main([str(directory)]) == 1
    assert explore.Paths.for_root(directory).seen.read_text().splitlines() == ["b.txt"]


def test_explicit_file_does_not_create_state(
    explore, monkeypatch, tmp_path: Path, state_home: Path
) -> None:
    target = tmp_path / "one.txt"
    target.write_text("one")

    shown = _viewer(explore, monkeypatch, ["next"])
    assert explore.main([str(target)]) == 0
    assert shown == ["one.txt"]
    assert not state_home.exists()


def _mpv_batch_result(explore, action: str, events: list[tuple[str, Path]]) -> object:
    return explore.MpvBatchResult(
        action=action,
        events=tuple(explore.MpvEvent(action=name, path=path) for name, path in events),
    )


def test_media_group_is_sent_to_one_mpv_batch(
    explore, monkeypatch, tmp_path: Path, state_home: Path
) -> None:
    directory = _directory(tmp_path, "photo10.png", "photo2.png", "photo1.png", "z.txt")

    calls: list[list[str]] = []

    def fake_batch(paths, kind, log_path):
        calls.append([path.name for path in paths])
        events: list[tuple[str, Path]] = []
        for path in paths:
            events.extend([("show", path), ("next", path)])
        return _mpv_batch_result(explore, "complete", [*events, ("finish", paths[-1])])

    monkeypatch.setattr(explore, "view_mpv_batch", fake_batch)
    shown = _viewer(explore, monkeypatch, ["quit"])

    assert explore.main([str(directory)]) == 0
    assert calls == [["photo1.png", "photo2.png", "photo10.png"]]
    assert shown == ["z.txt"]
    paths = explore.Paths.for_root(directory)
    assert paths.seen.read_text().splitlines() == [
        "photo1.png",
        "photo2.png",
        "photo10.png",
    ]


def test_mpv_batches_are_capped_at_128_files(
    explore, monkeypatch, tmp_path: Path, state_home: Path
) -> None:
    directory = tmp_path / "files"
    directory.mkdir()
    for number in range(1, 131):
        (directory / f"image{number}.png").write_bytes(b"")

    calls: list[list[str]] = []

    def fake_batch(paths, kind, log_path):
        calls.append([path.name for path in paths])
        events: list[tuple[str, Path]] = []
        for path in paths:
            events.extend([("show", path), ("next", path)])
        return _mpv_batch_result(explore, "complete", [*events, ("finish", paths[-1])])

    monkeypatch.setattr(explore, "view_mpv_batch", fake_batch)

    assert explore.main([str(directory)]) == 0
    assert [len(call) for call in calls] == [128, 2]
    assert calls[0][0] == "image1.png"
    assert calls[0][-1] == "image128.png"
    assert calls[1] == ["image129.png", "image130.png"]


def test_mpv_quit_keeps_batch_cursor_and_earlier_views(
    explore, monkeypatch, tmp_path: Path, state_home: Path
) -> None:
    directory = _directory(tmp_path, "one.png", "two.png", "three.png")

    def fake_batch(paths, kind, log_path):
        assert [path.name for path in paths] == ["one.png", "three.png", "two.png"]
        return _mpv_batch_result(
            explore,
            "quit",
            [
                ("show", paths[0]),
                ("next", paths[0]),
                ("show", paths[1]),
                ("quit", paths[1]),
            ],
        )

    monkeypatch.setattr(explore, "view_mpv_batch", fake_batch)

    assert explore.main([str(directory)]) == 0
    paths = explore.Paths.for_root(directory)
    assert paths.seen.read_text().splitlines() == ["one.png"]
    assert paths.cursor.read_text().strip() == "three.png"


def test_mpv_delete_event_trashes_files(
    explore, monkeypatch, tmp_path: Path, state_home: Path
) -> None:
    directory = _directory(tmp_path, "one.png", "two.png")
    monkeypatch.setattr(explore, "trash_path", lambda path: bool(path.unlink()) or True)

    def fake_batch(paths, kind, log_path):
        return _mpv_batch_result(
            explore,
            "complete",
            [
                ("show", paths[0]),
                ("delete", paths[0]),
                ("show", paths[1]),
                ("delete", paths[1]),
                ("finish", paths[1]),
            ],
        )

    monkeypatch.setattr(explore, "view_mpv_batch", fake_batch)

    assert explore.main([str(directory)]) == 0
    assert not (directory / "one.png").exists()
    assert not (directory / "two.png").exists()
    assert explore.Paths.for_root(directory).seen.read_text() == ""


def test_read_mpv_events_parses_nul_records(explore, tmp_path: Path) -> None:
    log = tmp_path / "events"
    log.write_bytes(b"show\0/a b.png\0next\0/a b.png\0")

    events = explore.read_mpv_events(log)

    assert events == (
        explore.MpvEvent("show", Path("/a b.png")),
        explore.MpvEvent("next", Path("/a b.png")),
    )
