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
