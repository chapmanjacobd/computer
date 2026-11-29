#!/usr/bin/env pytest

"""Tests for ``folders.mv.merge.common``."""

import sys
from pathlib import Path

import pytest


@pytest.fixture
def mv_merge(load_script):
    return load_script("folders.mv.merge.common.py")


def write_file(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def run_main(monkeypatch, module, *argv):
    monkeypatch.setattr(sys, "argv", ["folders.mv.merge.common.py", *map(str, argv)])
    module.main()


def test_get_all_folders_finds_nonempty_nested_folders(mv_merge, tmp_path):
    root = tmp_path / "root"
    write_file(root / "WithFile" / "a.txt")
    write_file(root / "Parent" / "Child" / "b.txt")
    (root / "Empty").mkdir(parents=True)

    assert set(mv_merge.get_all_folders(str(root))) == {
        "WithFile",
        "Parent",
        "Parent/Child",
    }


def test_get_folder_stats_counts_nested_files(mv_merge, tmp_path):
    root = tmp_path / "root"
    write_file(root / "Folder" / "a.txt", b"12345")
    write_file(root / "Folder" / "Sub" / "b.txt", b"1234567")

    assert mv_merge.get_folder_stats(str(root), "Folder") == (2, 12)


def test_get_folder_stats_handles_missing_path(mv_merge, tmp_path):
    assert mv_merge.get_folder_stats(str(tmp_path / "root"), "missing") == (0, 0)


def test_find_matching_folders_one_to_one(mv_merge, tmp_path):
    src = tmp_path / "src"
    dest = tmp_path / "dest"
    write_file(src / "Alpha" / "a.txt")
    write_file(src / "Beta" / "b.txt")
    write_file(src / "OnlySrc" / "c.txt")
    write_file(dest / "Alpha" / "x.txt")
    write_file(dest / "Beta" / "y.txt")
    write_file(dest / "OnlyDest" / "z.txt")

    matches = mv_merge.find_matching_folders(str(src), str(dest))

    assert sorted(matches) == [("Alpha", "Alpha"), ("Beta", "Beta")]


def test_find_matching_folders_ignores_one_sided_folders(mv_merge, tmp_path):
    src = tmp_path / "src"
    dest = tmp_path / "dest"
    write_file(src / "OnlySrc" / "a.txt")
    write_file(dest / "OnlyDest" / "b.txt")

    assert mv_merge.find_matching_folders(str(src), str(dest)) == []


def test_find_matching_folders_ignores_source_duplicates(mv_merge, tmp_path):
    src = tmp_path / "src"
    dest = tmp_path / "dest"
    write_file(src / "First" / "Show" / "a.txt")
    write_file(src / "Second" / "Show" / "b.txt")
    write_file(dest / "Show" / "c.txt")

    assert mv_merge.find_matching_folders(str(src), str(dest)) == []


def test_find_matching_folders_ignores_destination_duplicates(mv_merge, tmp_path):
    src = tmp_path / "src"
    dest = tmp_path / "dest"
    write_file(src / "Show" / "a.txt")
    write_file(dest / "First" / "Show" / "b.txt")
    write_file(dest / "Second" / "Show" / "c.txt")

    assert mv_merge.find_matching_folders(str(src), str(dest)) == []


def test_merge_folders_moves_nested_files_and_overwrites_conflicts(mv_merge, tmp_path):
    src = tmp_path / "src" / "Show"
    dest = tmp_path / "dest" / "Show"
    write_file(src / "a.txt", b"new-a")
    write_file(src / "nested" / "b.txt", b"b")
    write_file(src / "conflict.txt", b"new")
    write_file(dest / "conflict.txt", b"old")
    write_file(dest / "existing.txt", b"existing")

    merged = mv_merge.merge_folders(str(src), str(dest))

    assert merged == 3
    assert (dest / "a.txt").read_bytes() == b"new-a"
    assert (dest / "nested" / "b.txt").read_bytes() == b"b"
    assert (dest / "conflict.txt").read_bytes() == b"new"
    assert (dest / "existing.txt").read_bytes() == b"existing"
    assert not (src / "a.txt").exists()
    assert not (src / "nested" / "b.txt").exists()


def test_main_invalid_paths_exits_nonzero(mv_merge, tmp_path, monkeypatch):
    src = tmp_path / "src"
    dest = tmp_path / "dest"
    dest.mkdir()

    with pytest.raises(SystemExit) as excinfo:
        run_main(monkeypatch, mv_merge, src, dest)

    assert excinfo.value.code == 1


def test_main_no_matches_exits_zero(mv_merge, tmp_path, monkeypatch):
    src = tmp_path / "src"
    dest = tmp_path / "dest"
    write_file(src / "OnlySrc" / "a.txt")
    write_file(dest / "OnlyDest" / "b.txt")

    with pytest.raises(SystemExit) as excinfo:
        run_main(monkeypatch, mv_merge, src, dest)

    assert excinfo.value.code == 0
    assert (src / "OnlySrc" / "a.txt").exists()
    assert (dest / "OnlyDest" / "b.txt").exists()


def test_main_confirm_false_leaves_trees_untouched(mv_merge, tmp_path, monkeypatch):
    src = tmp_path / "src"
    dest = tmp_path / "dest"
    write_file(src / "Folder" / "a.txt", b"a")
    write_file(dest / "Folder" / "b.txt", b"b")
    monkeypatch.setattr(mv_merge.devices, "confirm", lambda *args, **kwargs: False)

    run_main(monkeypatch, mv_merge, src, dest)

    assert (src / "Folder" / "a.txt").read_bytes() == b"a"
    assert (dest / "Folder" / "b.txt").read_bytes() == b"b"
    assert not (dest / "Folder" / "a.txt").exists()
    assert not (src / "Folder" / "b.txt").exists()


def test_main_moves_smaller_source_into_destination(mv_merge, tmp_path, monkeypatch):
    src = tmp_path / "src"
    dest = tmp_path / "dest"
    write_file(src / "Folder" / "a.txt", b"small")
    write_file(dest / "Folder" / "b.txt", b"larger-destination")
    monkeypatch.setattr(mv_merge.devices, "confirm", lambda *args, **kwargs: True)

    run_main(monkeypatch, mv_merge, src, dest)

    assert not (src / "Folder" / "a.txt").exists()
    assert (dest / "Folder" / "a.txt").read_bytes() == b"small"
    assert (dest / "Folder" / "b.txt").read_bytes() == b"larger-destination"


def test_main_moves_smaller_destination_into_source_when_swapped(
    mv_merge, tmp_path, monkeypatch
):
    src = tmp_path / "src"
    dest = tmp_path / "dest"
    write_file(src / "Folder" / "a.txt", b"larger-source")
    write_file(dest / "Folder" / "b.txt", b"small")
    monkeypatch.setattr(mv_merge.devices, "confirm", lambda *args, **kwargs: True)

    run_main(monkeypatch, mv_merge, src, dest)

    assert (src / "Folder" / "a.txt").read_bytes() == b"larger-source"
    assert (src / "Folder" / "b.txt").read_bytes() == b"small"
    assert not (dest / "Folder" / "b.txt").exists()


def test_main_no_smallest_move_always_moves_to_destination(
    mv_merge, tmp_path, monkeypatch
):
    src = tmp_path / "src"
    dest = tmp_path / "dest"
    write_file(src / "Folder" / "a.txt", b"larger-source")
    write_file(dest / "Folder" / "b.txt", b"small")
    monkeypatch.setattr(mv_merge.devices, "confirm", lambda *args, **kwargs: True)

    run_main(monkeypatch, mv_merge, "--no-smallest-move", src, dest)

    assert not (src / "Folder" / "a.txt").exists()
    assert (dest / "Folder" / "a.txt").read_bytes() == b"larger-source"
    assert (dest / "Folder" / "b.txt").read_bytes() == b"small"
