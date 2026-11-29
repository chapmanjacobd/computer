#!/usr/bin/env pytest

"""Tests for ``files.modified.hist``."""

import argparse
import datetime
import os
from types import SimpleNamespace

import pytest


@pytest.fixture
def modified_hist(load_script):
    return load_script("files.modified.hist")


def make_file(path, mtime):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x")
    os.utime(path, (mtime, mtime))
    return path


@pytest.mark.parametrize(("value", "expected"), [("1", 1), ("20", 20), ("007", 7)])
def test_positive_int(modified_hist, value, expected):
    assert modified_hist.positive_int(value) == expected


@pytest.mark.parametrize("value", ["0", "-1", "-100"])
def test_positive_int_rejects_non_positive(modified_hist, value):
    with pytest.raises(argparse.ArgumentTypeError):
        modified_hist.positive_int(value)


def test_positive_int_rejects_non_numbers(modified_hist):
    with pytest.raises(ValueError):
        modified_hist.positive_int("many")


def test_split_paths_defaults_to_current_directory(modified_hist):
    assert modified_hist.split_paths([]) == (["."], [])


def test_split_paths_separates_existing_paths_from_fd_arguments(
    modified_hist, tmp_path
):
    directory = tmp_path / "root"
    directory.mkdir()
    file_path = make_file(tmp_path / "one file.txt", 1)

    paths, fd_args = modified_hist.split_paths(
        [str(directory), "--changed-within", "1d", str(file_path), "-t", "f"]
    )

    assert paths == [str(directory), str(file_path)]
    assert fd_args == ["--changed-within", "1d", "-t", "f"]


def test_split_paths_keeps_missing_paths_as_fd_arguments(modified_hist, tmp_path):
    missing = str(tmp_path / "missing")

    assert modified_hist.split_paths([missing]) == (["."], [missing])


def test_split_paths_does_not_consume_option_values_as_roots(modified_hist, tmp_path):
    directory = tmp_path / "excluded"
    directory.mkdir()

    paths, fd_args = modified_hist.split_paths(["--exclude", str(directory)])

    assert paths == ["."]
    assert fd_args == ["--exclude", str(directory)]


@pytest.mark.parametrize(
    ("values", "fraction", "expected"),
    [
        ([0, 10], 0.25, 2.5),
        ([0, 10], 0.75, 7.5),
        ([0, 1, 2, 3], 0.25, 0.75),
        ([0, 1, 2, 3], 0.5, 1.5),
        ([4], 0.25, 4),
        ([4], 1.0, 4),
        ([1, 2, 3], 0.0, 1),
        ([1, 2, 3], 1.0, 3),
    ],
)
def test_quartile(modified_hist, values, fraction, expected):
    assert modified_hist.quartile(values, fraction) == expected


def test_format_timestamp_uses_time_of_day_for_short_spans(modified_hist):
    timestamp = datetime.datetime(2020, 1, 2, 3, 4, 5).timestamp()

    assert modified_hist.format_timestamp(timestamp, 86399) == "03:04:05"


def test_format_timestamp_uses_date_for_full_day_spans(modified_hist):
    timestamp = datetime.datetime(2020, 1, 2, 3, 4, 5).timestamp()

    assert modified_hist.format_timestamp(timestamp, 86400) == "2020-01-02 03:04:05"


def test_print_chart_handles_no_records(modified_hist, capsys):
    modified_hist.print_chart([], 80, 20)

    assert capsys.readouterr().out == "Matches: 0.\n"


def test_print_chart_handles_single_timestamp(modified_hist, capsys):
    timestamp = datetime.datetime(2020, 1, 2, 3, 4, 5).timestamp()
    records = [(timestamp, b"only.txt")]

    modified_hist.print_chart(records, 80, 20)

    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Matches: 1."
    assert lines[1] == "Each ∎ represents a count of 1"
    assert "03:04:05" in lines[2]
    assert "[  1]" in lines[2]
    assert "∎" in lines[2]


def test_print_chart_buckets_records_by_time(modified_hist, capsys):
    start = datetime.datetime(2020, 1, 2, 3, 0, 0).timestamp()
    records = [
        (start, b"a.txt"),
        (start + 3600, b"b.txt"),
        (start + 7200, b"c.txt"),
    ]

    modified_hist.print_chart(records, 20, 2)

    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Matches: 3."
    assert lines[1] == "Each ∎ represents a count of 2"
    assert "03:00:00" in lines[2]
    assert "[  1]" in lines[2]
    assert "05:00:00" in lines[3]
    assert "[  2]" in lines[3]
    assert lines[3].count("∎") >= 1


def test_print_chart_supports_one_interval(modified_hist, capsys):
    start = datetime.datetime(2020, 1, 2, 3, 0, 0).timestamp()

    modified_hist.print_chart([(start, b"a"), (start + 60, b"b")], 40, 1)

    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Matches: 2."
    assert "[  2]" in lines[2]
    assert "∎" in lines[2]


def test_print_outliers_ignores_small_samples(modified_hist, capsys):
    modified_hist.print_outliers([(0.0, b"only")])
    modified_hist.print_outliers([])

    assert capsys.readouterr().out == ""


def test_print_outliers_prints_only_points_outside_the_fences(modified_hist, capsys):
    base = datetime.datetime(2020, 1, 2, 3, 0, 0).timestamp()
    records = [
        (base, b"early.txt"),
        (base + 1, b"b.txt"),
        (base + 2, b"c.txt"),
        (base + 3, b"d.txt"),
        (base + 4, b"e.txt"),
        (base + 1000, b"late.txt"),
    ]

    modified_hist.print_outliers(records)

    output = capsys.readouterr().out
    assert "late.txt" in output
    assert "early.txt" not in output
    assert output.count("\n") == 1


def test_find_files_reads_nul_separated_fd_output(modified_hist, tmp_path, monkeypatch):
    first = make_file(tmp_path / "a file.txt", 1000)
    second = make_file(tmp_path / "üñïçødé.txt", 2000)
    nested_directory = tmp_path / "nested"
    nested_directory.mkdir()
    payload = (
        b"\0".join(os.fsencode(path) for path in (first, second, nested_directory))
        + b"\0"
    )
    commands = []

    def fake_run(command, stdout, stderr):
        commands.append(command)
        return SimpleNamespace(stdout=payload, stderr=b"", returncode=0)

    monkeypatch.setattr(modified_hist.shutil, "which", lambda name: "fd")
    monkeypatch.setattr(modified_hist.subprocess, "run", fake_run)

    records = modified_hist.find_files(str(tmp_path), ["--hidden"])

    assert records == [(1000.0, os.fsencode(first)), (2000.0, os.fsencode(second))]
    assert commands == [
        [
            "fd",
            "--type",
            "file",
            "--print0",
            "--hidden",
            "--",
            ".",
            str(tmp_path),
        ]
    ]


def test_find_files_pins_exact_file_searches(modified_hist, tmp_path, monkeypatch):
    exact = make_file(tmp_path / "exact.txt", 1000)
    sibling = make_file(tmp_path / "sibling.txt", 2000)
    commands = []

    def fake_run(command, stdout, stderr):
        commands.append(command)
        return SimpleNamespace(
            stdout=os.fsencode(sibling) + b"\0" + os.fsencode(exact) + b"\0",
            stderr=b"",
            returncode=0,
        )

    monkeypatch.setattr(modified_hist.shutil, "which", lambda name: "fdfind")
    monkeypatch.setattr(modified_hist.subprocess, "run", fake_run)

    records = modified_hist.find_files(str(exact), [])

    assert records == [(1000.0, os.fsencode(exact))]
    assert commands[0][:5] == ["fdfind", "--type", "file", "--print0", "--max-depth"]
    assert commands[0][5:7] == ["1", "--"]
    assert commands[0][-1] == str(tmp_path)


def test_find_files_requires_fd(modified_hist, tmp_path, monkeypatch):
    monkeypatch.setattr(modified_hist.shutil, "which", lambda name: None)

    with pytest.raises(FileNotFoundError):
        modified_hist.find_files(str(tmp_path), [])


def test_find_files_rejects_missing_root(modified_hist, tmp_path):
    with pytest.raises(RuntimeError):
        modified_hist.find_files(str(tmp_path / "missing"), [])


def test_find_files_rejects_fd_failure(modified_hist, tmp_path, monkeypatch):
    monkeypatch.setattr(modified_hist.shutil, "which", lambda name: "fd")
    monkeypatch.setattr(
        modified_hist.subprocess,
        "run",
        lambda command, stdout, stderr: SimpleNamespace(
            stdout=b"", stderr=b"", returncode=2
        ),
    )

    with pytest.raises(RuntimeError):
        modified_hist.find_files(str(tmp_path), [])
