#!/usr/bin/env pytest

"""Tests for sleepstudy's /proc sampling, tallying, and output."""

from collections import Counter

import pytest


@pytest.fixture
def sleepstudy(load_script):
    return load_script("sleepstudy")


def add_process(root, pid, *, wchan, cmdline=b"", comm=b"process"):
    """Create a fake /proc/<pid> directory under *root*."""
    process = root / pid
    process.mkdir()
    (process / "wchan").write_text(wchan)
    (process / "cmdline").write_bytes(cmdline)
    (process / "comm").write_bytes(comm)


def test_scan_finds_sleeping_processes_and_skips_running_ones(sleepstudy, tmp_path):
    add_process(tmp_path, "10", wchan="hrtimer_nanosleep\n", cmdline=b"sleep\x00900\x00", comm=b"sleep")
    add_process(tmp_path, "11", wchan="0\n", cmdline=b"busy\x00", comm=b"busy")
    add_process(tmp_path, "12", wchan="worker_thread\n", comm=b"kworker/0:1")

    sleepers = {sleeper.pid: sleeper for sleeper in sleepstudy.scan(str(tmp_path))}

    assert set(sleepers) == {"10", "12"}
    assert sleepers["10"].function == "hrtimer_nanosleep"
    assert sleepers["10"].command == "sleep 900"
    assert sleepers["12"].label == "[kworker/0:1]"


def test_scan_skips_processes_that_disappear_mid_read(sleepstudy, tmp_path):
    # wchan exists but the other files do not, as if the process exited between reads.
    (tmp_path / "42").mkdir()
    (tmp_path / "42" / "wchan").write_text("do_wait\n")

    assert sleepstudy.scan(str(tmp_path)) == []


def test_scan_survives_non_utf8_command_lines(sleepstudy, tmp_path):
    add_process(tmp_path, "7", wchan="futex_do_wait\n", cmdline=b"bad\xffcommand\x00", comm=b"bad")

    [sleeper] = sleepstudy.scan(str(tmp_path))

    assert sleeper.pid == "7"


def test_tally_groups_sleepers_by_function(sleepstudy):
    sleepers = [
        sleepstudy.Sleeper("1", "ep_poll", "server", "server"),
        sleepstudy.Sleeper("2", "ep_poll", "client", "client"),
        sleepstudy.Sleeper("3", "do_wait", "shell", "shell"),
    ]

    counts = sleepstudy.tally(sleepers, aggregate_system=True)

    assert counts == {"ep_poll": 2, "do_wait": 1}


def test_tally_keeps_processes_separate(sleepstudy):
    sleepers = [
        sleepstudy.Sleeper("1", "ep_poll", "server", "server"),
        sleepstudy.Sleeper("2", "ep_poll", "client", "client"),
    ]

    counts = sleepstudy.tally(sleepers, aggregate_system=False)

    assert {sleeper.pid: count for sleeper, count in counts.items()} == {"1": 1, "2": 1}


def test_report_sorts_by_count_descending(sleepstudy, capsys):
    counts = Counter({"ep_poll": 2, "do_wait": 5, "futex_do_wait": 3})

    sleepstudy.report(counts, aggregate_system=True, show_percent=False)

    assert capsys.readouterr().out.splitlines() == [
        "5\tdo_wait",
        "3\tfutex_do_wait",
        "2\tep_poll",
    ]


def test_report_percentage_is_share_of_all_sleeping_observations(sleepstudy, capsys):
    counts = Counter({"do_wait": 5, "ep_poll": 5})

    sleepstudy.report(counts, aggregate_system=True, show_percent=True)

    assert capsys.readouterr().out.splitlines() == [
        "5 (50.0%)\tdo_wait",
        "5 (50.0%)\tep_poll",
    ]


def test_report_shows_function_command_and_pid_per_process(sleepstudy, capsys):
    counts = Counter({sleepstudy.Sleeper("10", "hrtimer_nanosleep", "sleep 900", "sleep"): 4})

    sleepstudy.report(counts, aggregate_system=False, show_percent=False)

    assert capsys.readouterr().out == "4\thrtimer_nanosleep\tsleep 900:10\n"
