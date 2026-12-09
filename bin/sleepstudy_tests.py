#!/usr/bin/env pytest

"""Tests for sleepstudy's /proc sampling, tallying, and output."""

import os
import pwd
import re
from collections import Counter

import pytest


@pytest.fixture
def sleepstudy(load_script):
    return load_script("sleepstudy")


def add_task(process, tid, *, wchan, comm=b"process"):
    """Create a fake /proc/<pid>/task/<tid> directory."""
    task = process / "task" / str(tid)
    task.mkdir(parents=True, exist_ok=True)
    (task / "wchan").write_text(wchan)
    (task / "comm").write_bytes(comm)


def add_process(root, pid, *, wchan, cmdline=b"", comm=b"process"):
    """Create a fake process with one task, returning its /proc/<pid> directory."""
    process = root / pid
    process.mkdir()
    (process / "cmdline").write_bytes(cmdline)
    add_task(process, pid, wchan=wchan, comm=comm)
    return process


def test_scan_finds_sleeping_processes_and_skips_running_ones(sleepstudy, tmp_path):
    add_process(tmp_path, "10", wchan="hrtimer_nanosleep\n", cmdline=b"sleep\x00900\x00", comm=b"sleep")
    add_process(tmp_path, "11", wchan="0\n", cmdline=b"busy\x00", comm=b"busy")
    add_process(tmp_path, "12", wchan="worker_thread\n", comm=b"kworker/0:1")

    sleepers = {sleeper.tid: sleeper for sleeper in sleepstudy.scan(str(tmp_path))}

    assert set(sleepers) == {"10", "12"}
    assert sleepers["10"].function == "hrtimer_nanosleep"
    assert sleepers["10"].command == "sleep 900"
    assert sleepers["12"].label == "[kworker/0:1]"


def test_scan_with_threads_reports_each_sleeping_thread(sleepstudy, tmp_path):
    process = add_process(tmp_path, "100", wchan="0\n", cmdline=b"server\x00", comm=b"server")
    add_task(process, "100", wchan="ep_poll\n", comm=b"server")
    add_task(process, "101", wchan="futex_do_wait\n", comm=b"worker")
    add_task(process, "102", wchan="0\n", comm=b"worker")

    sleepers = sorted(sleepstudy.scan(str(tmp_path), include_threads=True))

    assert [(sleeper.pid, sleeper.tid, sleeper.function) for sleeper in sleepers] == [
        ("100", "100", "ep_poll"),
        ("100", "101", "futex_do_wait"),
    ]


def test_scan_ignores_non_leader_threads_by_default(sleepstudy, tmp_path):
    process = add_process(tmp_path, "100", wchan="ep_poll\n", cmdline=b"server\x00", comm=b"server")
    add_task(process, "101", wchan="futex_do_wait\n", comm=b"worker")

    [sleeper] = sleepstudy.scan(str(tmp_path))

    assert (sleeper.pid, sleeper.tid) == ("100", "100")


def test_scan_skips_processes_that_disappear_mid_read(sleepstudy, tmp_path):
    # wchan exists but cmdline does not, as if the process exited between reads.
    process = tmp_path / "42"
    (process / "task").mkdir(parents=True)
    add_task(process, "42", wchan="do_wait\n")

    assert sleepstudy.scan(str(tmp_path)) == []


def test_scan_survives_non_utf8_command_lines(sleepstudy, tmp_path):
    add_process(tmp_path, "7", wchan="futex_do_wait\n", cmdline=b"bad\xffcommand\x00", comm=b"bad")

    [sleeper] = sleepstudy.scan(str(tmp_path))

    assert sleeper.pid == "7"


def test_scan_filters_by_pid(sleepstudy, tmp_path):
    add_process(tmp_path, "10", wchan="ep_poll\n", cmdline=b"server\x00")
    add_process(tmp_path, "11", wchan="ep_poll\n", cmdline=b"client\x00")

    process_filter = sleepstudy.ProcessFilter(pids=frozenset({"11"}))

    assert [sleeper.pid for sleeper in sleepstudy.scan(str(tmp_path), process_filter=process_filter)] == ["11"]


def test_scan_filters_by_user(sleepstudy, tmp_path):
    add_process(tmp_path, "10", wchan="ep_poll\n", cmdline=b"server\x00")
    add_process(tmp_path, "11", wchan="ep_poll\n", cmdline=b"client\x00")

    mine = sleepstudy.ProcessFilter(uids=frozenset({os.getuid()}))
    other = sleepstudy.ProcessFilter(uids=frozenset({os.getuid() + 1}))

    assert {sleeper.pid for sleeper in sleepstudy.scan(str(tmp_path), process_filter=mine)} == {"10", "11"}
    assert sleepstudy.scan(str(tmp_path), process_filter=other) == []


def test_scan_filters_by_command_pattern(sleepstudy, tmp_path):
    add_process(tmp_path, "10", wchan="ep_poll\n", cmdline=b"python3 server.py\x00")
    add_process(tmp_path, "11", wchan="ep_poll\n", cmdline=b"bash\x00")
    add_process(tmp_path, "12", wchan="worker_thread\n", comm=b"kworker/0:1")

    process_filter = sleepstudy.ProcessFilter(pattern=re.compile("server|kworker"))

    labels = {sleeper.label for sleeper in sleepstudy.scan(str(tmp_path), process_filter=process_filter)}

    assert labels == {"python3 server.py", "[kworker/0:1]"}


def test_process_filter_requires_every_condition(sleepstudy):
    process_filter = sleepstudy.ProcessFilter(
        pids=frozenset({"1"}),
        uids=frozenset({1000}),
        pattern=re.compile("firefox"),
    )

    assert process_filter.matches("1", "firefox --new-window", 1000)
    assert not process_filter.matches("2", "firefox --new-window", 1000)
    assert not process_filter.matches("1", "firefox --new-window", 1001)
    assert not process_filter.matches("1", "chrome", 1000)


def test_process_filter_without_conditions_matches_everything(sleepstudy):
    process_filter = sleepstudy.ProcessFilter()

    assert process_filter.matches("1", "anything", None)


def test_build_process_filter_splits_and_deduplicates_lists(sleepstudy):
    process_filter = sleepstudy.build_process_filter(["1,2", "2, 3"], [], None)

    assert process_filter.pids == frozenset({"1", "2", "3"})


def test_build_process_filter_resolves_user_names(sleepstudy):
    try:
        name = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        pytest.skip("current UID has no passwd entry")

    process_filter = sleepstudy.build_process_filter([], [name, str(os.getuid())], None)

    assert process_filter.uids == frozenset({os.getuid()})


@pytest.mark.parametrize(
    ("pids", "users", "command", "message"),
    [
        (["not-a-pid"], [], None, "invalid PID"),
        ([], ["no-such-user-zzz"], None, "unknown user"),
        ([], [], "[", "invalid regular expression"),
    ],
)
def test_build_process_filter_rejects_bad_input(sleepstudy, pids, users, command, message):
    with pytest.raises(ValueError, match=message):
        sleepstudy.build_process_filter(pids, users, command)


def test_tally_groups_sleepers_by_function(sleepstudy):
    sleepers = [
        sleepstudy.Sleeper("1", "1", "ep_poll", "server", ""),
        sleepstudy.Sleeper("2", "2", "ep_poll", "client", ""),
        sleepstudy.Sleeper("3", "3", "do_wait", "shell", ""),
    ]

    counts = sleepstudy.tally(sleepers, aggregate_system=True)

    assert counts == {"ep_poll": 2, "do_wait": 1}


def test_tally_keeps_processes_separate(sleepstudy):
    sleepers = [
        sleepstudy.Sleeper("1", "1", "ep_poll", "server", ""),
        sleepstudy.Sleeper("2", "2", "ep_poll", "client", ""),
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
    counts = Counter({sleepstudy.Sleeper("10", "10", "hrtimer_nanosleep", "sleep 900", ""): 4})

    sleepstudy.report(counts, aggregate_system=False, show_percent=False)

    assert capsys.readouterr().out == "4\thrtimer_nanosleep\tsleep 900:10\n"


def test_report_distinguishes_threads_from_their_process(sleepstudy, capsys):
    counts = Counter(
        {
            sleepstudy.Sleeper("10", "10", "ep_poll", "server", ""): 2,
            sleepstudy.Sleeper("10", "11", "futex_do_wait", "server", ""): 1,
        }
    )

    sleepstudy.report(counts, aggregate_system=False, show_percent=False)

    assert capsys.readouterr().out.splitlines() == [
        "2\tep_poll\tserver:10",
        "1\tfutex_do_wait\tserver:10/11",
    ]
