#!/usr/bin/env pytest

"""Tests for ``folders.merge.common``."""

import argparse
import os
import sys
from pathlib import Path

import pytest


@pytest.fixture
def merge(load_script):
    return load_script("folders.merge.common.py")


def write_file(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def make_args(paths, **overrides):
    values = {
        "paths": [str(path) for path in paths],
        "exclude": set(),
        "exclude_part": set(),
        "min_count": None,
        "max_count": None,
        "min_size": None,
        "max_size": None,
        "max_total_count": None,
        "max_total_size": None,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def test_get_all_folders_skips_hidden_excluded_and_empty(merge, tmp_path):
    root = tmp_path / "root"
    write_file(root / "Visible" / "a.txt")
    write_file(root / ".hidden" / "a.txt")
    write_file(root / "EXCLUDED" / "a.txt")
    (root / "Empty").mkdir(parents=True)

    args = make_args([root], exclude={"excluded"})

    assert set(merge.get_all_folders(args)) == {"Visible"}


def test_get_all_folders_skips_excluded_subtrees(merge, tmp_path):
    root = tmp_path / "root"
    write_file(root / "Keep" / "a.txt")
    write_file(root / "SkipMe" / "nested" / "b.txt")

    args = make_args([root], exclude_part={"skipme"})

    assert set(merge.get_all_folders(args)) == {"Keep"}


def test_get_all_folders_skips_numbered_folders(merge, tmp_path):
    root = tmp_path / "root"
    write_file(root / "Disc1" / "a.txt")
    write_file(root / "Season 2" / "a.txt")
    write_file(root / "123" / "a.txt")
    write_file(root / "Show" / "a.txt")

    args = make_args([root])

    assert set(merge.get_all_folders(args)) == {"Show"}


def test_get_folder_stats_counts_nested_files(merge, tmp_path):
    root = tmp_path / "root"
    write_file(root / "Folder" / "a.txt", b"12345")
    write_file(root / "Folder" / "Sub" / "b.txt", b"1234567")

    assert merge.get_folder_stats(str(root), "Folder") == (2, 12)


def test_get_folder_stats_handles_missing_path(merge, tmp_path):
    assert merge.get_folder_stats(str(tmp_path / "root"), "missing") == (0, 0)


def test_get_folder_stats_skips_unreadable_files(merge, tmp_path, monkeypatch):
    root = tmp_path / "root"
    write_file(root / "Folder" / "good.txt", b"1234")
    write_file(root / "Folder" / "bad.txt", b"123456")

    real_getsize = os.path.getsize

    def failing_getsize(path):
        if str(path).endswith("bad.txt"):
            raise OSError("unreadable")
        return real_getsize(path)

    monkeypatch.setattr(os.path, "getsize", failing_getsize)

    assert merge.get_folder_stats(str(root), "Folder") == (1, 4)


@pytest.mark.parametrize(
    ("duplicates", "folder", "expected"),
    [
        (["/a/foo"], "/a/foo/child", True),
        (["/a/foo"], "/a/foo/child/deep", True),
        (["/a/foo"], "/a/foo", False),
        (["/a/foo"], "/a/foobar", False),
        (["/a/foo"], "/a/other", False),
        (["/a/foo", "/b/bar"], "/b/bar/child", True),
    ],
)
def test_is_descendant(merge, duplicates, folder, expected):
    assert merge.is_descendant(duplicates, folder) is expected


def test_find_duplicate_folders_uses_shallowest_location_as_destination(
    merge, tmp_path
):
    first = tmp_path / "first"
    second = tmp_path / "second"
    write_file(first / "Show" / "a.txt", b"a" * 10)
    write_file(second / "Deep" / "Show" / "b.txt", b"b" * 20)

    args = make_args([first, second])
    groups = merge.find_duplicate_folders(args)

    assert len(groups) == 1
    group = groups[0]
    assert group["basename"] == "Show"
    assert group["dest"]["root"] == str(first)
    assert group["dest"]["rel_path"] == "Show"
    assert [source["rel_path"] for source in group["sources"]] == ["Deep/Show"]
    assert group["total_files"] == 2
    assert group["total_size"] == 30


def test_find_duplicate_folders_skips_descendants_of_sources(merge, tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    write_file(first / "Show" / "a.txt")
    write_file(second / "Deep" / "Show" / "b.txt")
    write_file(second / "Deep" / "Show" / "Sub" / "c.txt")
    write_file(second / "Deep" / "Show" / "Other" / "Sub" / "d.txt")

    args = make_args([first, second])
    groups = merge.find_duplicate_folders(args)

    assert [group["basename"] for group in groups] == ["Show"]


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({}, True),
        ({"min_count": 1}, True),
        ({"min_count": 2}, False),
        ({"max_count": 1}, True),
        ({"max_count": 0}, False),
        ({"min_size": 5}, True),
        ({"min_size": 100}, False),
        ({"max_size": 25}, True),
        ({"max_size": 15}, False),
        ({"max_total_count": 2}, True),
        ({"max_total_count": 1}, False),
        ({"max_total_size": 30}, True),
        ({"max_total_size": 29}, False),
    ],
)
def test_find_duplicate_folders_applies_filters(merge, tmp_path, filters, expected):
    first = tmp_path / "first"
    second = tmp_path / "second"
    write_file(first / "Album" / "a.txt", b"a" * 10)
    write_file(second / "Album" / "b.txt", b"b" * 20)

    groups = merge.find_duplicate_folders(make_args([first, second], **filters))

    assert bool(groups) is expected


def test_find_duplicate_folders_requires_two_matching_folders(merge, tmp_path):
    root = tmp_path / "root"
    write_file(root / "Only" / "a.txt")

    assert merge.find_duplicate_folders(make_args([root])) == []


def test_merge_folders_moves_nested_files_and_creates_empty_directories(
    merge, tmp_path
):
    src = tmp_path / "src" / "Show"
    dest = tmp_path / "dest" / "Show"
    write_file(src / "a.txt", b"new-a")
    write_file(src / "nested" / "b.txt", b"b")
    (src / "empty").mkdir(parents=True)
    write_file(src / "conflict.txt", b"new")
    write_file(dest / "conflict.txt", b"old")
    write_file(dest / "existing.txt", b"existing")

    merged = merge.merge_folders(str(src), str(dest))

    assert merged == 3
    assert (dest / "a.txt").read_bytes() == b"new-a"
    assert (dest / "nested" / "b.txt").read_bytes() == b"b"
    assert (dest / "empty").is_dir()
    assert (dest / "conflict.txt").read_bytes() == b"new"
    assert (dest / "existing.txt").read_bytes() == b"existing"
    assert not (src / "a.txt").exists()
    assert not (src / "nested" / "b.txt").exists()


def test_merge_folders_reports_and_keeps_file_when_move_fails(
    merge, tmp_path, monkeypatch, capsys
):
    src = tmp_path / "src" / "Show"
    dest = tmp_path / "dest" / "Show"
    write_file(src / "good.txt", b"good")
    write_file(src / "bad.txt", b"bad")
    real_move = merge.shell_utils.rename_move_file

    def flaky_move(source, destination):
        if str(source).endswith("bad.txt"):
            raise OSError("boom")
        return real_move(source, destination)

    monkeypatch.setattr(merge.shell_utils, "rename_move_file", flaky_move)

    merged = merge.merge_folders(str(src), str(dest))

    assert merged == 1
    assert (dest / "good.txt").read_bytes() == b"good"
    assert not (dest / "bad.txt").exists()
    assert (src / "bad.txt").read_bytes() == b"bad"
    assert "Error moving" in capsys.readouterr().out


def test_make_rank_decile_func_empty_distribution(merge):
    func = merge.make_rank_decile_func([])

    assert func(0) == 0
    assert func(100) == 0


def test_make_rank_decile_func_uniform_distribution(merge):
    func = merge.make_rank_decile_func([10, 10, 10, 10], n=10)

    assert func(10) == 0
    assert func(5) == 0


def test_make_rank_decile_func_uneven_distribution(merge):
    func = merge.make_rank_decile_func([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], n=10)

    assert func(1) == 0
    assert func(5) == 4
    assert func(10) == 9
    assert func(11) == 9


def test_make_rank_decile_func_custom_deciles(merge):
    func = merge.make_rank_decile_func([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], n=4)

    assert func(1) == 0
    assert func(5) == 1
    assert func(10) == 3


def test_main_simulate_reports_duplicates_without_merging(
    merge, tmp_path, monkeypatch, capsys
):
    first = tmp_path / "first"
    second = tmp_path / "second"
    write_file(first / "Show" / "a.txt", b"a")
    write_file(second / "Show" / "b.txt", b"b")
    monkeypatch.setattr(
        sys,
        "argv",
        ["folders.merge.common.py", "--simulate", str(first), str(second)],
    )

    merge.main()

    output = capsys.readouterr().out
    assert "Found 1 duplicate folder name(s)" in output
    assert "Simulating merging:" in output
    assert (first / "Show" / "a.txt").read_bytes() == b"a"
    assert (second / "Show" / "b.txt").read_bytes() == b"b"
