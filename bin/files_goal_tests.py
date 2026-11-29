#!/usr/bin/env pytest

"""Tests for ``files.goal``."""

import sys
from pathlib import Path

import pytest


@pytest.fixture
def goal(load_script):
    return load_script("files.goal")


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
    monkeypatch.setattr(sys, "argv", ["files.goal", *map(str, argv)])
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


def test_scan_directory_finds_nested_media(goal, tmp_path, monkeypatch):
    root = tmp_path / "staging"
    write_file(root / "a.mp4", 10)
    write_file(root / "nested" / "b.mp3", 20)
    write_file(root / "nested" / "notes.txt", 30)
    (root / "Empty").mkdir(parents=True)
    install_probe(monkeypatch, goal, duration=10.0)

    files = goal.scan_directory(root)

    assert {Path(f.path).name for f in files} == {"a.mp4", "b.mp3"}
    assert all(f.duration == 10.0 for f in files)


def test_scan_directory_missing_path_returns_empty(goal, tmp_path):
    assert goal.scan_directory(tmp_path / "missing") == []


def test_sort_files_by_bitrate_size_duration_and_name(goal):
    def info(name, size, duration, bitrate):
        return goal.FileInfo(
            path=Path(name), size=size, duration=duration, bitrate=bitrate
        )

    low = info("b.mp4", 10, 1.0, 100.0)
    high = info("a.mp4", 40, 2.0, 300.0)
    unknown = info("c.mp4", 5, None, None)
    files = [low, high, unknown]

    assert [f.path.name for f in goal.sort_files(files, "bitrate")] == [
        "a.mp4",
        "b.mp4",
        "c.mp4",
    ]
    assert [f.path.name for f in goal.sort_files(files, "bitrate", reverse=False)] == [
        "c.mp4",
        "b.mp4",
        "a.mp4",
    ]

    assert [f.path.name for f in goal.sort_files(files, "size")] == [
        "a.mp4",
        "b.mp4",
        "c.mp4",
    ]
    assert [f.path.name for f in goal.sort_files(files, "size", reverse=False)] == [
        "c.mp4",
        "b.mp4",
        "a.mp4",
    ]

    assert [f.path.name for f in goal.sort_files(files, "duration")] == [
        "a.mp4",
        "b.mp4",
        "c.mp4",
    ]
    assert [f.path.name for f in goal.sort_files(files, "duration", reverse=False)] == [
        "c.mp4",
        "b.mp4",
        "a.mp4",
    ]

    assert [f.path.name for f in goal.sort_files(files, "name")] == [
        "c.mp4",
        "b.mp4",
        "a.mp4",
    ]
    assert [f.path.name for f in goal.sort_files(files, "name", reverse=False)] == [
        "a.mp4",
        "b.mp4",
        "c.mp4",
    ]

    assert goal.sort_files(files, "unknown") is files


def test_move_file_moves_real_file(goal, tmp_path):
    src = write_file(tmp_path / "staging" / "a.mp4", 5)
    dest = tmp_path / "backing" / "nested" / "a.mp4"

    goal.move_file(src, dest)

    assert not src.exists()
    assert dest.read_bytes() == b"xxxxx"


def test_main_moves_file_exceeding_max_size(goal, tmp_path, monkeypatch):
    backing = tmp_path / "backing"
    staging = tmp_path / "staging"
    backing.mkdir()
    write_file(staging / "big.mp4", 2000)
    install_probe(monkeypatch, goal)

    run_main(monkeypatch, goal, "--size=-1500b", backing, staging)

    assert not (staging / "big.mp4").exists()
    assert (backing / "big.mp4").stat().st_size == 2000


def test_main_leaves_file_within_max_size(goal, tmp_path, monkeypatch):
    backing = tmp_path / "backing"
    staging = tmp_path / "staging"
    backing.mkdir()
    write_file(staging / "small.mp4", 1000)
    install_probe(monkeypatch, goal)

    run_main(monkeypatch, goal, "--size=-2000b", backing, staging)

    assert (staging / "small.mp4").stat().st_size == 1000
    assert not (backing / "small.mp4").exists()


def test_main_adds_file_to_satisfy_min_size(goal, tmp_path, monkeypatch):
    backing = tmp_path / "backing"
    staging = tmp_path / "staging"
    write_file(backing / "big.mp4", 2000)
    staging.mkdir()
    install_probe(monkeypatch, goal)

    run_main(monkeypatch, goal, "--size=+1000b", backing, staging)

    assert not (backing / "big.mp4").exists()
    assert (staging / "big.mp4").stat().st_size == 2000


def test_main_simulate_does_not_move(goal, tmp_path, monkeypatch):
    backing = tmp_path / "backing"
    staging = tmp_path / "staging"
    backing.mkdir()
    write_file(staging / "big.mp4", 2000)
    install_probe(monkeypatch, goal)

    run_main(monkeypatch, goal, "--size=-1500b", "--simulate", backing, staging)

    assert (staging / "big.mp4").exists()
    assert not (backing / "big.mp4").exists()


def test_main_skips_files_without_duration(goal, tmp_path, monkeypatch):
    backing = tmp_path / "backing"
    staging = tmp_path / "staging"
    backing.mkdir()
    write_file(staging / "unknown.mp4", 2000)
    install_probe(monkeypatch, goal, duration=0)

    run_main(monkeypatch, goal, "--size=-1500b", backing, staging)

    assert (staging / "unknown.mp4").exists()
    assert not (backing / "unknown.mp4").exists()


def test_main_missing_backing_directory_exits_nonzero(goal, tmp_path, monkeypatch):
    missing = tmp_path / "missing"
    staging = tmp_path / "staging"

    monkeypatch.setattr(sys, "argv", ["files.goal", str(missing), str(staging)])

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
