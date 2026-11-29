#!/usr/bin/env pytest

"""Tests for the ``Dirmon`` state machine in ``cp.settled.py``."""

import hashlib
import os
import re

import pytest


class Clock:
    """Minimal replacement for the ``time`` module with a settable clock."""

    def __init__(self, now=1000.0):
        self.now = now

    def time(self):
        return self.now


@pytest.fixture
def settled(load_script):
    module = load_script("cp.settled.py")
    module.Hasher = hashlib.sha1
    return module


def use_clock(monkeypatch, settled, now=1000.0):
    clock = Clock(now)
    monkeypatch.setattr(settled, "time", clock)
    return clock


def make_mon(settled, src, dst, **overrides):
    values = {
        "keep_src": True,
        "log": [],
        "sf1": [],
        "sf2": [],
        "debounce": 0,
        "dir_linger": 0,
        "no_atomic": False,
        "keep_ptn": None,
        "ign_ptn": None,
    }
    values.update(overrides)
    return settled.Dirmon(str(src), str(dst), **values)


@pytest.fixture
def trees(tmp_path):
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    return src, dst


def test_first_scan_records_files_without_copying_before_debounce(
    settled, trees, monkeypatch
):
    src, dst = trees
    clock = use_clock(monkeypatch, settled)
    source = src / "a.txt"
    source.write_text("hello")
    mon = make_mon(settled, src, dst, debounce=5)

    mon.check_once()

    assert source.exists()
    assert not (dst / "a.txt").exists()
    assert str(source) in mon.known_files

    clock.now = 1004
    mon.check_once()
    assert not (dst / "a.txt").exists()

    clock.now = 1005
    mon.check_once()
    assert (dst / "a.txt").read_text() == "hello"


def test_copy_mode_keeps_source(settled, trees, monkeypatch):
    src, dst = trees
    use_clock(monkeypatch, settled)
    source = src / "a.txt"
    source.write_text("hello")

    make_mon(settled, src, dst).check_once()

    assert source.exists()
    assert (dst / "a.txt").read_text() == "hello"


def test_move_mode_removes_source(settled, trees, monkeypatch):
    src, dst = trees
    use_clock(monkeypatch, settled)
    source = src / "a.txt"
    source.write_text("hello")

    make_mon(settled, src, dst, keep_src=False).check_once()

    assert not source.exists()
    assert (dst / "a.txt").read_text() == "hello"


def test_ignored_file_is_never_copied(settled, trees, monkeypatch):
    src, dst = trees
    use_clock(monkeypatch, settled)
    ignored = src / "skip.txt"
    ignored.write_text("ignore me")
    kept = src / "keep.txt"
    kept.write_text("keep me")

    mon = make_mon(settled, src, dst, ign_ptn=re.compile(r"^skip"))

    mon.check_once()

    assert ignored.exists()
    assert not (dst / "skip.txt").exists()
    assert (dst / "keep.txt").read_text() == "keep me"
    assert "skip.txt" in mon.ignored_files


def test_kept_pattern_directory_is_not_removed(settled, trees, monkeypatch):
    src, dst = trees
    clock = use_clock(monkeypatch, settled)
    keep_dir = src / "keepdir"
    keep_dir.mkdir()
    (keep_dir / "a.txt").write_text("hello")
    mon = make_mon(
        settled,
        src,
        dst,
        keep_src=False,
        dir_linger=5,
        keep_ptn=re.compile(r"^keepdir$"),
    )

    mon.check_once()
    clock.now = 1010
    mon.check_once()

    assert keep_dir.is_dir()
    assert not (keep_dir / "a.txt").exists()
    assert (dst / "keepdir" / "a.txt").read_text() == "hello"


def test_empty_directory_is_removed_only_after_linger(settled, trees, monkeypatch):
    src, dst = trees
    clock = use_clock(monkeypatch, settled)
    empty = src / "empty"
    empty.mkdir()
    mon = make_mon(settled, src, dst, dir_linger=10)

    mon.check_once()
    assert empty.is_dir()

    clock.now = 1005
    mon.check_once()
    assert empty.is_dir()

    clock.now = 1011
    mon.check_once()
    assert not empty.exists()


def test_changed_file_is_copied_again(settled, trees, monkeypatch):
    src, dst = trees
    clock = use_clock(monkeypatch, settled)
    source = src / "a.txt"
    source.write_text("one")
    mon = make_mon(settled, src, dst)

    mon.check_once()
    assert (dst / "a.txt").read_text() == "one"

    source.write_text("two is longer")
    os.utime(source, (2000, 2000))
    clock.now = 1010
    mon.check_once()

    assert (dst / "a.txt").read_text() == "two is longer"


def test_mtime_only_change_with_same_contents_is_not_recopied(
    settled, trees, monkeypatch
):
    src, dst = trees
    clock = use_clock(monkeypatch, settled)
    source = src / "a.txt"
    source.write_text("same")
    calls = []
    real_copyfile = settled.copyfile

    def spy_copyfile(src_path, dst_path):
        calls.append(src_path)
        return real_copyfile(src_path, dst_path)

    monkeypatch.setattr(settled, "copyfile", spy_copyfile)
    mon = make_mon(settled, src, dst)

    mon.check_once()
    os.utime(source, (3000, 3000))
    clock.now = 1010
    mon.check_once()

    assert calls == [str(source)]
    assert (dst / "a.txt").read_text() == "same"


def test_state_files_receive_pending_ready_and_idle_updates(
    settled, trees, monkeypatch
):
    src, dst = trees
    clock = use_clock(monkeypatch, settled)
    state1 = trees[0].parent / "state1.txt"
    state2 = trees[0].parent / "state2.txt"
    (src / "a.txt").write_text("hello")
    mon = make_mon(settled, src, dst, debounce=5, sf1=[str(state1)], sf2=[str(state2)])

    mon.check_once()
    pending = state1.read_text()
    assert "pending busy files in source folder" in pending
    assert "a.txt" in pending
    assert not state2.exists()

    clock.now = 1006
    mon.check_once()
    ready = state1.read_text()
    assert "files are being transferred to destination" in ready
    assert "a.txt" in ready
    assert (dst / "a.txt").read_text() == "hello"
    assert float(state2.read_text()) == 1006.0


def test_transfer_log_records_successful_copy(settled, trees, monkeypatch):
    src, dst = trees
    use_clock(monkeypatch, settled)
    log = trees[0].parent / "transfer.log"
    (src / "a.txt").write_text("hello")

    make_mon(settled, src, dst, log=[str(log)]).check_once()

    contents = log.read_text()
    assert "file-relpath" in contents
    assert "a.txt" in contents


def test_unchanged_file_is_not_copied_twice(settled, trees, monkeypatch):
    src, dst = trees
    clock = use_clock(monkeypatch, settled)
    (src / "a.txt").write_text("hello")
    calls = []
    real_copyfile = settled.copyfile

    def spy_copyfile(src_path, dst_path):
        calls.append(src_path)
        return real_copyfile(src_path, dst_path)

    monkeypatch.setattr(settled, "copyfile", spy_copyfile)
    mon = make_mon(settled, src, dst)

    mon.check_once()
    clock.now = 1010
    mon.check_once()

    assert calls == [str(src / "a.txt")]
    assert (dst / "a.txt").read_text() == "hello"


@pytest.mark.parametrize("keep_src", [True, False])
def test_existing_identical_target_is_skipped(settled, trees, monkeypatch, keep_src):
    src, dst = trees
    use_clock(monkeypatch, settled)
    source = src / "a.txt"
    source.write_text("hello")
    (dst / "a.txt").write_text("hello")
    calls = []
    monkeypatch.setattr(settled, "copyfile", lambda *args: calls.append(args))

    mon = make_mon(settled, src, dst, keep_src=keep_src)

    mon.check_once()

    assert calls == []
    assert (dst / "a.txt").read_text() == "hello"
    if keep_src:
        assert source.exists()
    else:
        assert not source.exists()


def test_existing_different_target_is_replaced(settled, trees, monkeypatch):
    src, dst = trees
    use_clock(monkeypatch, settled)
    (src / "a.txt").write_text("new")
    (dst / "a.txt").write_text("old")

    make_mon(settled, src, dst).check_once()

    assert (dst / "a.txt").read_text() == "new"
    assert (src / "a.txt").read_text() == "new"


def test_target_directory_name_occupied_by_file_is_replaced(
    settled, trees, monkeypatch
):
    src, dst = trees
    use_clock(monkeypatch, settled)
    (src / "folder").mkdir()
    (src / "folder" / "a.txt").write_text("hello")
    (dst / "folder").write_text("not a directory")

    make_mon(settled, src, dst).check_once()

    assert (dst / "folder").is_dir()
    assert (dst / "folder" / "a.txt").read_text() == "hello"


def test_kept_file_pattern_in_move_mode_is_copied_not_removed(
    settled, trees, monkeypatch
):
    src, dst = trees
    use_clock(monkeypatch, settled)
    protected = src / "protected.txt"
    protected.write_text("hello")

    mon = make_mon(
        settled,
        src,
        dst,
        keep_src=False,
        keep_ptn=re.compile(r"^protected\.txt$"),
    )

    mon.check_once()

    assert protected.read_text() == "hello"
    assert (dst / "protected.txt").read_text() == "hello"


def test_transfer_failure_keeps_source_and_forgets_file(settled, trees, monkeypatch):
    src, dst = trees
    use_clock(monkeypatch, settled)
    source = src / "a.txt"
    source.write_text("hello")

    def failing_copyfile(*args):
        raise OSError("disk full")

    monkeypatch.setattr(settled, "copyfile", failing_copyfile)
    mon = make_mon(settled, src, dst)

    mon.check_once()

    assert source.read_text() == "hello"
    assert not (dst / "a.txt").exists()
    assert str(source) not in mon.known_files
    assert str(source) not in mon.kept_files


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="mkfifo unavailable")
def test_non_regular_file_is_ignored(settled, trees, monkeypatch):
    src, dst = trees
    use_clock(monkeypatch, settled)
    os.mkfifo(src / "pipe")
    (src / "a.txt").write_text("hello")

    mon = make_mon(settled, src, dst)

    mon.check_once()

    assert "pipe" in mon.ignored_files
    assert not (dst / "pipe").exists()
    assert (dst / "a.txt").read_text() == "hello"


def test_no_atomic_uses_copy_and_delete(settled, trees, monkeypatch):
    src, dst = trees
    use_clock(monkeypatch, settled)
    source = src / "a.txt"
    source.write_text("hello")
    calls = []
    real_copyfile = settled.copyfile

    def spy_copyfile(src_path, dst_path):
        calls.append((src_path, dst_path))
        return real_copyfile(src_path, dst_path)

    monkeypatch.setattr(settled, "copyfile", spy_copyfile)
    mon = make_mon(settled, src, dst, keep_src=False, no_atomic=True)

    mon.check_once()

    assert calls == [(str(source), str(dst / "a.txt"))]
    assert not source.exists()
    assert (dst / "a.txt").read_text() == "hello"


def test_hashfile_returns_content_digest(settled, tmp_path):
    path = tmp_path / "data"
    path.write_bytes(b"hello world")

    assert settled.hashfile(str(path)) == hashlib.sha1(b"hello world").hexdigest()


def test_copyfile_copies_contents_and_reports_digest(settled, tmp_path):
    source = tmp_path / "source"
    source.write_bytes(b"hello world")
    dest = tmp_path / "dest"

    digest, duration = settled.copyfile(str(source), str(dest))

    assert digest == hashlib.sha1(b"hello world").hexdigest()
    assert dest.read_bytes() == b"hello world"
    assert duration >= 0


def test_unix2iso_formats_known_timestamp(settled):
    assert settled.unix2iso(86400) == "1970-01-02 00:00:00"


def test_unix2iso_zero_uses_current_time(settled):
    value = settled.unix2iso(0)

    assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", value)


def test_walkdir_recurses_and_detects_recursive_symlinks(settled, tmp_path):
    root = tmp_path / "root"
    (root / "sub").mkdir(parents=True)
    (root / "a.txt").write_text("a")
    (root / "sub" / "b.txt").write_text("b")
    (root / "loop").symlink_to(root, target_is_directory=True)
    err = []

    entries = list(settled.walkdir(err, str(root), []))
    relpaths = {os.path.relpath(path, root) for path, _stat in entries}

    assert {"a.txt", "sub", "sub/b.txt", "loop"} <= relpaths
    assert any(message == "recursive-symlink" for _path, message in err)
