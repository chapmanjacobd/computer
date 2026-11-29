#!/usr/bin/env pytest

"""Tests for ``folder.goal``."""

import sys
from pathlib import Path

import pytest


@pytest.fixture
def goal(load_script):
    return load_script("folder.goal")


def install_probe(monkeypatch, module, duration=10.0):
    """Replace ``FFProbe`` with a deterministic fake."""

    class StubProbe:
        def __init__(self, path, *args):
            self.path = path
            self.duration = duration

    monkeypatch.setattr(module, "FFProbe", StubProbe)


def write_file(path: Path, size: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


def run_main(monkeypatch, goal, *argv):
    monkeypatch.setattr(sys, "argv", ["folder.goal", *map(str, argv)])
    goal.main()


@pytest.mark.parametrize(
    ("constraint", "expected"),
    [
        ("6", (6, 6)),
        (" 6 ", (6, 6)),
        ("+6", (6, float("inf"))),
        ("-6", (0, 6)),
        ("6%10", (5.4, 6.6)),
        ("+6%10", (6, 6.6)),
        ("-6%10", (0, 6.6)),
    ],
)
def test_parse_constraint(goal, constraint, expected):
    assert goal.parse_constraint(float, constraint) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("constraints", "expected"),
    [
        ([], (0, float("inf"))),
        (["+5", "-10"], (5, 10)),
        (["-10", "+5"], (5, 10)),
        (["+6", "+8"], (8, float("inf"))),
        (["-6", "-8"], (0, 6)),
        (["6%10", "+6.5"], (6.5, 6.6)),
    ],
)
def test_combine_constraints(goal, constraints, expected):
    assert goal.combine_constraints(constraints, float) == pytest.approx(expected)


def test_get_file_info_computes_bitrate(goal, tmp_path, monkeypatch):
    path = write_file(tmp_path / "media.mp4", 100)
    install_probe(monkeypatch, goal, duration=4.0)

    info = goal.get_file_info(path)

    assert info.path == path
    assert info.size == 100
    assert info.duration == 4.0
    assert info.bitrate == pytest.approx(200.0)


def test_get_file_info_handles_probe_failure(goal, tmp_path, monkeypatch):
    path = write_file(tmp_path / "media.mp4", 100)

    class BrokenProbe:
        def __init__(self, path, *args):
            raise RuntimeError("no ffprobe")

    monkeypatch.setattr(goal, "FFProbe", BrokenProbe)

    info = goal.get_file_info(path)

    assert info.size == 100
    assert info.duration is None
    assert info.bitrate is None


def test_get_file_info_zero_duration_has_no_bitrate(goal, tmp_path, monkeypatch):
    path = write_file(tmp_path / "media.mp4", 100)
    install_probe(monkeypatch, goal, duration=0)

    info = goal.get_file_info(path)

    assert info.duration == 0
    assert info.bitrate is None


def test_scan_directory_finds_nested_media(goal, tmp_path, monkeypatch):
    root = tmp_path / "staging"
    write_file(root / "One" / "a.mp4", 10)
    write_file(root / "Two" / "b.mp3", 20)
    write_file(root / "Two" / "notes.txt", 30)
    (root / "Empty").mkdir(parents=True)
    install_probe(monkeypatch, goal, duration=10.0)

    files = goal.scan_directory(root)

    assert {Path(f.path).name for f in files} == {"a.mp4", "b.mp3"}
    assert all(f.duration == 10.0 for f in files)


def test_scan_directory_missing_path_returns_empty(goal, tmp_path):
    assert goal.scan_directory(tmp_path / "missing") == []


def test_group_by_folders_sums_direct_children(goal, tmp_path):
    base = tmp_path / "staging"

    def info(relative, size, duration):
        return goal.FileInfo(
            path=base / relative, size=size, duration=duration, bitrate=None
        )

    files = [
        info("One/a.mp4", 10, 1.0),
        info("One/b.mp4", 20, 2.0),
        info("Two/c.mp3", 5, None),
        info("loose.mp4", 1, 0.0),
    ]

    folders = {
        folder.path.name: folder for folder in goal.group_by_folders(files, base)
    }

    assert set(folders) == {"One", "Two"}
    assert folders["One"].size == 30
    assert folders["One"].duration == 3.0
    assert folders["One"].file_count == 2
    assert folders["Two"].size == 5
    assert folders["Two"].duration == 0
    assert folders["Two"].file_count == 1


def test_sort_folders_by_size_duration_bitrate_and_name(goal):
    def folder(name, size, duration):
        return goal.FolderInfo(
            path=Path(name),
            size=size,
            duration=duration,
            file_count=1,
            files=[],
        )

    small = folder("small", 10, 10)
    medium = folder("Medium", 40, 5)
    large = folder("large", 80, 1)
    folders = [small, medium, large]

    assert [f.path.name for f in goal.sort_folders(folders, "size")] == [
        "large",
        "Medium",
        "small",
    ]
    assert [f.path.name for f in goal.sort_folders(folders, "size", reverse=False)] == [
        "small",
        "Medium",
        "large",
    ]

    assert [f.path.name for f in goal.sort_folders(folders, "duration")] == [
        "small",
        "Medium",
        "large",
    ]
    assert [
        f.path.name for f in goal.sort_folders(folders, "duration", reverse=False)
    ] == [
        "large",
        "Medium",
        "small",
    ]

    # Bitrate is size * 8 / duration: small=8, Medium=64, large=640.
    assert [f.path.name for f in goal.sort_folders(folders, "bitrate")] == [
        "large",
        "Medium",
        "small",
    ]
    assert [
        f.path.name for f in goal.sort_folders(folders, "bitrate", reverse=False)
    ] == [
        "small",
        "Medium",
        "large",
    ]

    assert [f.path.name for f in goal.sort_folders(folders, "name")] == [
        "small",
        "large",
        "Medium",
    ]
    assert [f.path.name for f in goal.sort_folders(folders, "name", reverse=False)] == [
        "Medium",
        "large",
        "small",
    ]

    assert goal.sort_folders(folders, "unknown") is folders


def test_move_folder_moves_real_tree(goal, tmp_path):
    src = tmp_path / "staging" / "Show"
    write_file(src / "a.txt", 3)
    write_file(src / "nested" / "b.txt", 4)
    dest = tmp_path / "backing" / "Show"

    goal.move_folder(src, dest)

    assert not src.exists()
    assert (dest / "a.txt").read_bytes() == b"xxx"
    assert (dest / "nested" / "b.txt").read_bytes() == b"xxxx"


def test_main_moves_folder_exceeding_max_size(goal, tmp_path, monkeypatch):
    backing = tmp_path / "backing"
    staging = tmp_path / "staging"
    backing.mkdir()
    write_file(staging / "Big" / "a.mp4", 2000)
    install_probe(monkeypatch, goal)

    run_main(monkeypatch, goal, "--size=-1500b", backing, staging)

    assert not (staging / "Big").exists()
    assert (backing / "Big" / "a.mp4").stat().st_size == 2000


def test_main_leaves_folder_within_max_size(goal, tmp_path, monkeypatch):
    backing = tmp_path / "backing"
    staging = tmp_path / "staging"
    backing.mkdir()
    write_file(staging / "Small" / "a.mp4", 1000)
    install_probe(monkeypatch, goal)

    run_main(monkeypatch, goal, "--size=-2000b", backing, staging)

    assert (staging / "Small" / "a.mp4").stat().st_size == 1000
    assert not (backing / "Small").exists()


def test_main_moves_folder_exceeding_max_duration(goal, tmp_path, monkeypatch):
    backing = tmp_path / "backing"
    staging = tmp_path / "staging"
    backing.mkdir()
    write_file(staging / "Long" / "a.mp4", 1000)
    install_probe(monkeypatch, goal, duration=10.0)

    run_main(monkeypatch, goal, "--duration=-5s", backing, staging)

    assert not (staging / "Long").exists()
    assert (backing / "Long" / "a.mp4").exists()


def test_main_adds_folder_to_satisfy_min_size(goal, tmp_path, monkeypatch):
    backing = tmp_path / "backing"
    staging = tmp_path / "staging"
    write_file(backing / "Big" / "a.mp4", 2000)
    staging.mkdir()
    install_probe(monkeypatch, goal)

    run_main(monkeypatch, goal, "--size=+1000b", backing, staging)

    assert not (backing / "Big").exists()
    assert (staging / "Big" / "a.mp4").stat().st_size == 2000


def test_main_simulate_does_not_move(goal, tmp_path, monkeypatch):
    backing = tmp_path / "backing"
    staging = tmp_path / "staging"
    backing.mkdir()
    write_file(staging / "Big" / "a.mp4", 2000)
    install_probe(monkeypatch, goal)

    run_main(monkeypatch, goal, "--size=-1500b", "--simulate", backing, staging)

    assert (staging / "Big" / "a.mp4").exists()
    assert not (backing / "Big").exists()


def test_main_missing_backing_directory_exits_nonzero(goal, tmp_path, monkeypatch):
    missing = tmp_path / "missing"
    staging = tmp_path / "staging"

    monkeypatch.setattr(sys, "argv", ["folder.goal", str(missing), str(staging)])

    with pytest.raises(SystemExit) as excinfo:
        goal.main()

    assert excinfo.value.code == 1
    assert not staging.exists()


def test_main_creates_missing_staging_directory(goal, tmp_path, monkeypatch):
    backing = tmp_path / "backing"
    staging = tmp_path / "staging"
    backing.mkdir()
    install_probe(monkeypatch, goal)

    run_main(monkeypatch, goal, backing, staging)

    assert staging.is_dir()
