#!/usr/bin/env pytest

"""Tests for ``organize.fstree``."""

from __future__ import annotations

import io
import json
import os
import pty
import select
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture
def organize(load_script):
    return load_script("organize.fstree")


def run(organize, monkeypatch, argv: list[str], answers: str = "") -> int:
    monkeypatch.setattr(sys, "stdin", io.StringIO(answers))
    return organize.main(argv)


def choices_path(state: Path) -> Path:
    return state / "organize.fstree" / "choices.json"


def run_pty(organize, argv: list[str], answers: list[bytes]) -> tuple[int, str]:
    """Run the script on a pty, feeding each answer after the target prompt."""
    master, slave = pty.openpty()
    process = subprocess.Popen(
        [sys.executable, str(Path(organize.__file__)), *argv],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
    )
    os.close(slave)
    output = b""
    prompt = b"[i=ignore, rh=reverse, ?=choices, q=quit]: "
    try:
        for answer in answers:
            while prompt not in output:
                ready, _, _ = select.select([master], [], [], 5)
                assert ready, f"timed out waiting for prompt; output={output!r}"
                chunk = os.read(master, 4096)
                assert chunk, f"process exited early; output={output!r}"
                output += chunk
            os.write(master, answer)
            output = output.replace(prompt, b"", 1)
        while True:
            ready, _, _ = select.select([master], [], [], 5)
            if not ready:
                if process.poll() is not None:
                    break
                raise AssertionError(f"timed out waiting for exit; output={output!r}")
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            output += chunk
        process.wait(timeout=5)
    finally:
        os.close(master)
        if process.poll() is None:
            process.kill()
            process.wait()
    return process.returncode, output.decode(errors="replace")


def test_moves_unknown_directory_to_chosen_category(organize, tmp_path, monkeypatch):
    root = tmp_path / "dump"
    root.mkdir()
    incoming = root / "incoming-release"
    incoming.mkdir()
    for index in range(3):
        (incoming / f"clip-{index}.mkv").write_text("video")

    state = tmp_path / "state"
    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "audio/music\n",
    )

    assert rc == 0
    assert (root / "audio" / "music" / "incoming-release").is_dir()
    assert not incoming.exists()
    saved = json.loads(choices_path(state).read_text())
    assert saved["incoming-release"] == "audio/music"


def test_prints_first_20_names_inside_directory_being_classified(
    organize, tmp_path, monkeypatch, capsys
):
    root = tmp_path / "root"
    root.mkdir()
    box = root / "box"
    box.mkdir()
    for index in range(25):
        (box / f"member-{index:02}.txt").write_text("x")

    state = tmp_path / "state"
    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "i\n",
    )

    assert rc == 0
    out = capsys.readouterr().out
    for index in range(20):
        assert f"member-{index:02}.txt" in out
    for index in range(20, 25):
        assert f"member-{index:02}.txt" not in out


def test_ignore_is_remembered_between_invocations(
    organize, tmp_path, monkeypatch, capsys
):
    root = tmp_path / "root"
    root.mkdir()
    kept = root / "keep-me"
    kept.write_text("keep")
    state = tmp_path / "state"

    assert (
        run(
            organize,
            monkeypatch,
            [str(root), "--state-dir", str(state)],
            "i\n",
        )
        == 0
    )
    assert kept.exists()
    assert json.loads(choices_path(state).read_text())["keep-me"] is None

    capsys.readouterr()
    assert run(organize, monkeypatch, [str(root), "--state-dir", str(state)], "") == 0
    out = capsys.readouterr().out
    assert kept.exists()
    assert "keep-me" not in out


def test_ignored_folder_name_is_reused_in_another_root(organize, tmp_path, monkeypatch):
    state = tmp_path / "state"
    first_root = tmp_path / "first"
    first_root.mkdir()
    ignored = first_root / "ignored-folder"
    ignored.mkdir()
    (ignored / "keep.txt").write_text("data")

    assert (
        run(
            organize,
            monkeypatch,
            [str(first_root), "--state-dir", str(state)],
            "i\n",
        )
        == 0
    )
    assert (first_root / "ignored-folder").is_dir()

    second_root = tmp_path / "second"
    second_root.mkdir()
    reused = second_root / "ignored-folder"
    reused.mkdir()
    (reused / "keep.txt").write_text("data")

    assert (
        run(organize, monkeypatch, [str(second_root), "--state-dir", str(state)], "")
        == 0
    )
    assert reused.is_dir()
    assert json.loads(choices_path(state).read_text()) == {"ignored-folder": None}


def test_remembered_target_moves_matching_entry_in_another_root(
    organize, tmp_path, monkeypatch
):
    state = tmp_path / "state"
    first_root = tmp_path / "first"
    first_root.mkdir()
    (first_root / "shared-folder").mkdir()
    (first_root / "shared-folder" / "file.txt").write_text("data")

    assert (
        run(
            organize,
            monkeypatch,
            [str(first_root), "--state-dir", str(state)],
            "video\n",
        )
        == 0
    )
    assert (first_root / "check" / "video" / "shared-folder").is_dir()

    second_root = tmp_path / "second"
    second_root.mkdir()
    (second_root / "shared-folder").mkdir()
    (second_root / "shared-folder" / "file.txt").write_text("data")

    assert (
        run(organize, monkeypatch, [str(second_root), "--state-dir", str(state)], "")
        == 0
    )
    assert (second_root / "check" / "video" / "shared-folder").is_dir()
    assert not (second_root / "shared-folder").exists()


@pytest.mark.parametrize(
    "target",
    [
        "video",
        "audio",
        "audio/music",
        "self/finances",
        "projects/cinematograph",
    ],
)
def test_accepts_mktree_category_targets(organize, tmp_path, monkeypatch, target):
    root = tmp_path / "dump"
    root.mkdir()
    item = root / "item"
    item.write_text("data")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        f"{target}\n",
    )

    assert rc == 0
    assert (root / target / "item").is_file()
    assert not item.exists()


def test_rejects_answers_outside_mktree_constraints(organize, tmp_path, monkeypatch):
    root = tmp_path / "dump"
    root.mkdir()
    item = root / "mystery"
    item.write_text("data")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "music\naudio/video\n../video\ndump/video\nvideo\n",
    )

    assert rc == 0
    assert (root / "video" / "mystery").is_file()
    assert json.loads(choices_path(state).read_text())["mystery"] == "video"


def test_existing_tree_directories_are_not_asked_about(organize, tmp_path, monkeypatch):
    root = tmp_path / "dump"
    root.mkdir()
    existing = root / "audio" / "music" / "existing-song.mp3"
    existing.parent.mkdir(parents=True)
    existing.write_text("audio")
    (root / "video").mkdir()
    loose_file = root / "loose.mp4"
    loose_file.write_text("video")

    state = tmp_path / "state"
    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "video\n",
    )

    assert rc == 0
    assert (root / "video" / "loose.mp4").is_file()
    assert existing.is_file()
    assert not loose_file.exists()


def test_entry_named_like_task_is_classified_inside_task_root(
    organize, tmp_path, monkeypatch
):
    root = tmp_path / "dump"
    root.mkdir()
    (root / "archive").mkdir()
    (root / "archive" / "file.txt").write_text("data")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "video\n",
    )

    assert rc == 0
    assert (root / "video" / "archive").is_dir()


def test_rh_moves_child_into_check_task_grouped_under_original_folder(
    organize, tmp_path, monkeypatch
):
    root = tmp_path / "d2"
    root.mkdir()
    broken = root / "broken"
    broken.mkdir()
    child = broken / "89.234.156.205"
    child.mkdir()
    (child / "movie.mkv").write_text("video")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "rh\naudio/music\n",
    )

    assert rc == 0
    moved = root / "check" / "audio" / "music" / "broken" / "89.234.156.205"
    assert (moved / "movie.mkv").is_file()
    assert not child.exists()
    assert broken.is_dir()
    assert json.loads(choices_path(state).read_text()) == {
        "89.234.156.205": "audio/music"
    }


def test_rh_task_folder_blends_category_children(organize, tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    broken = root / "broken"
    archive = broken / "archive"
    text = archive / "text"
    text.mkdir(parents=True)
    (text / "article.pdf").write_text("text")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "rh\narchive\n",
    )

    assert rc == 0
    moved = root / "archive" / "text" / "broken" / "article.pdf"
    assert moved.is_file()
    assert not archive.exists()
    assert not (root / "check").exists()


def test_rh_task_folder_with_category_is_invalid(
    organize, tmp_path, monkeypatch, capsys
):
    root = tmp_path / "root"
    root.mkdir()
    broken = root / "broken"
    broken.mkdir()
    archive = broken / "archive"
    (archive / "text").mkdir(parents=True)
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "rh\narchive/text\nq\n",
    )

    assert rc == 0
    assert "invalid target 'archive/text'" in capsys.readouterr().out
    assert archive.is_dir()


def test_rh_task_folder_requires_directory(organize, tmp_path, monkeypatch, capsys):
    root = tmp_path / "root"
    root.mkdir()
    broken = root / "broken"
    broken.mkdir()
    item = broken / "item.txt"
    item.write_text("data")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "rh\narchive\nvideo\n",
    )

    assert rc == 0
    assert "task folders only work on directories" in capsys.readouterr().out
    assert (root / "check" / "video" / "broken" / "item.txt").is_file()
    assert not (root / "archive").exists()


def test_rh_inside_task_folder_keeps_existing_task(organize, tmp_path, monkeypatch):
    dump = tmp_path / "d2" / "dump"
    dump.mkdir(parents=True)
    broken = dump / "broken"
    broken.mkdir()
    child = broken / "release"
    child.mkdir()
    (child / "file.txt").write_text("data")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(dump), "--state-dir", str(state)],
        "rh\narchive\nvideo\n",
    )

    assert rc == 0
    assert (dump / "video" / "broken" / "release").is_dir()
    assert not (tmp_path / "d2" / "archive").exists()
    assert not (dump / "archive").exists()


def test_rh_uses_task_already_present_in_root_path(organize, tmp_path, monkeypatch):
    dump = tmp_path / "d2" / "dump"
    dump.mkdir(parents=True)
    broken = dump / "broken"
    broken.mkdir()
    child = broken / "release"
    child.mkdir()
    (child / "file.txt").write_text("data")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(dump), "--state-dir", str(state)],
        "rh\nvideo\n",
    )

    assert rc == 0
    assert (dump / "video" / "broken" / "release").is_dir()
    assert broken.is_dir()
    assert not (dump / "check").exists()
    assert json.loads(choices_path(state).read_text()) == {"release": "video"}


def test_rh_uses_remembered_choice_for_child_name(organize, tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    broken = root / "broken"
    broken.mkdir()
    (broken / "release").mkdir()
    (broken / "release" / "file.txt").write_text("data")
    state = tmp_path / "state"
    choices_path(state).parent.mkdir(parents=True)
    choices_path(state).write_text(json.dumps({"release": "video"}))

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "rh\naudio/music\n",
    )

    assert rc == 0
    assert (root / "check" / "video" / "broken" / "release").is_dir()
    assert not (root / "check" / "audio").exists()
    assert json.loads(choices_path(state).read_text()) == {"release": "video"}


def test_rh_never_moves_outside_root_when_ancestor_looks_like_task(
    organize, tmp_path, monkeypatch
):
    root = tmp_path / "dump" / "work"
    root.mkdir(parents=True)
    broken = root / "broken"
    broken.mkdir()
    child = broken / "item"
    child.mkdir()
    (child / "file.txt").write_text("data")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "rh\nvideo\n",
    )

    assert rc == 0
    assert (root / "check" / "video" / "broken" / "item").is_dir()
    assert not (tmp_path / "dump" / "video").exists()


def test_rh_is_only_valid_for_directories(organize, tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    item = root / "file.txt"
    item.write_text("data")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "rh\ni\n",
    )

    assert rc == 0
    assert item.is_file()
    assert json.loads(choices_path(state).read_text()) == {"file.txt": None}


def test_rh_auto_moves_unambiguous_category_directories_under_full_category_group(
    organize, tmp_path, monkeypatch
):
    root = tmp_path / "d2"
    root.mkdir()
    broken = root / "broken"
    broken.mkdir()
    (broken / "audio").mkdir()
    (broken / "audio" / "song.mp3").write_text("audio")
    (broken / "audiobooks").mkdir()
    (broken / "audiobooks" / "book.mp3").write_text("audio")
    (broken / "music").mkdir()
    (broken / "music" / "track.mp3").write_text("audio")
    child = broken / "item"
    child.mkdir()
    (child / "file.txt").write_text("data")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "rh\naudio\nvideo\naudio/music\n",
    )

    assert rc == 0
    assert (root / "check" / "audio" / "broken" / "song.mp3").is_file()
    assert (root / "check" / "audio" / "audiobooks" / "broken" / "book.mp3").is_file()
    assert (root / "check" / "video" / "broken" / "item").is_dir()
    assert (root / "check" / "audio" / "music" / "broken" / "track.mp3").is_file()
    assert not (broken / "audio").exists()
    assert not (broken / "audiobooks").exists()
    assert not (broken / "music").exists()


def test_rh_merges_into_existing_omitted_name_destination(
    organize, tmp_path, monkeypatch
):
    root = tmp_path / "d2"
    root.mkdir()
    broken = root / "broken"
    broken.mkdir()
    audio = broken / "audio"
    audio.mkdir()
    (audio / "song.mp3").write_text("audio")
    existing = root / "check" / "audio" / "broken"
    existing.mkdir(parents=True)
    (existing / "existing.txt").write_text("existing")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "rh\naudio\n",
    )

    assert rc == 0
    assert (existing / "song.mp3").is_file()
    assert (existing / "existing.txt").is_file()
    assert not audio.exists()
    assert not (root / "check" / "audio" / "audio").exists()
    assert json.loads(choices_path(state).read_text()) == {"audio": "audio"}


def test_rh_reuses_omitted_name_for_remembered_choice(
    organize, tmp_path, monkeypatch
):
    root = tmp_path / "d2"
    root.mkdir()
    broken = root / "broken"
    audio = broken / "audio"
    audio.mkdir(parents=True)
    (audio / "first.mp3").write_text("audio")
    state = tmp_path / "state"

    assert (
        run(
            organize,
            monkeypatch,
            [str(root), "--state-dir", str(state)],
            "rh\naudio\n",
        )
        == 0
    )

    second = root / "broken2" / "audio"
    second.mkdir(parents=True)
    (second / "second.mp3").write_text("audio")

    assert (
        run(
            organize,
            monkeypatch,
            [str(root), "--state-dir", str(state)],
            "rh\n",
        )
        == 0
    )

    destination = root / "check" / "audio" / "broken2"
    assert (destination / "second.mp3").is_file()
    assert not (destination / "audio").exists()
    assert not second.exists()


def test_symlink_to_directory_is_not_previewed_or_reversed(
    organize, tmp_path, monkeypatch, capsys
):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private.txt").write_text("secret")
    root = tmp_path / "dump"
    root.mkdir()
    link = root / "linked"
    link.symlink_to(outside, target_is_directory=True)
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "rh\nvideo\n",
    )

    assert rc == 0
    out = capsys.readouterr().out
    assert "private.txt" not in out
    assert "rh only works on directories" in out
    destination = root / "video" / "linked"
    assert destination.is_symlink()
    assert destination.resolve() == outside.resolve()
    assert not link.exists()
    assert not link.is_symlink()
    assert (outside / "private.txt").read_text() == "secret"


def test_symlink_conflict_preserves_link_and_existing_destination(
    organize, tmp_path, monkeypatch
):
    outside = tmp_path / "outside"
    outside.mkdir()
    target = outside / "file.txt"
    target.write_text("target")
    root = tmp_path / "dump"
    root.mkdir()
    link = root / "same-name"
    link.symlink_to(target)
    existing = root / "video" / "same-name"
    existing.parent.mkdir(parents=True)
    existing.write_text("existing")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "video\n",
    )

    assert rc == 0
    moved = root / "video" / "same-name"
    assert moved.is_symlink()
    assert moved.resolve() == target.resolve()
    assert (root / "video" / "same-name_1").read_text() == "existing"
    assert target.read_text() == "target"


def test_checks_root_and_first_level_task_directories(organize, tmp_path, monkeypatch):
    root = tmp_path / "fsroot"
    root.mkdir()
    root_loose = root / "root-loose"
    root_loose.write_text("data")
    check = root / "check"
    check.mkdir()
    check_loose = check / "check-loose"
    check_loose.write_text("data")
    existing = check / "video" / "existing.mp4"
    existing.parent.mkdir(parents=True)
    existing.write_text("video")
    dump = root / "dump"
    dump.mkdir()
    dump_loose = dump / "dump-loose"
    dump_loose.mkdir()
    (dump_loose / "file.txt").write_text("data")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "video\naudio/music\nimage\n",
    )

    assert rc == 0
    assert (root / "check" / "video" / "root-loose").is_file()
    assert not root_loose.exists()
    assert (check / "audio" / "music" / "check-loose").is_file()
    assert not check_loose.exists()
    assert (dump / "image" / "dump-loose").is_dir()
    assert not dump_loose.exists()
    assert existing.is_file()
    assert json.loads(choices_path(state).read_text()) == {
        "root-loose": "video",
        "check-loose": "audio/music",
        "dump-loose": "image",
    }


def test_single_check_dir_at_root_is_structural(organize, tmp_path, monkeypatch):
    root = tmp_path / "d2"
    root.mkdir()
    (root / "check").mkdir()
    item = root / "item"
    item.write_text("data")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "i\n",
    )

    assert rc == 0
    assert json.loads(choices_path(state).read_text()) == {"item": None}


def test_query_lists_targets_then_accepts_answer(
    organize, tmp_path, monkeypatch, capsys
):
    root = tmp_path / "dump"
    root.mkdir()
    (root / "item").write_text("data")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "?\naudio/music\n",
    )

    assert rc == 0
    out = capsys.readouterr().out
    assert "audio/music" in out
    assert "projects/cinematograph" in out
    assert (root / "audio" / "music" / "item").is_file()


def test_conflicting_destination_is_merged_without_prompt(
    organize, tmp_path, monkeypatch
):
    root = tmp_path / "dump"
    root.mkdir()
    source = root / "same-name"
    source.write_text("source")
    existing = root / "video" / "same-name"
    existing.parent.mkdir()
    existing.write_text("existing")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "video\n",
    )

    assert rc == 0
    assert (root / "video" / "same-name").read_text() == "source"
    assert (root / "video" / "same-name_1").read_text() == "existing"
    assert not source.exists()
    assert json.loads(choices_path(state).read_text())["same-name"] == "video"


def test_conflicting_directory_destination_is_merged_with_parent_mode(
    organize, tmp_path, monkeypatch
):
    root = tmp_path / "dump"
    root.mkdir()
    source = root / "same-name"
    source.mkdir()
    (source / "incoming.txt").write_text("incoming")
    existing = root / "video" / "same-name"
    existing.mkdir(parents=True)
    (existing / "existing.txt").write_text("existing")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "video\n",
    )

    assert rc == 0
    assert (existing / "incoming.txt").read_text() == "incoming"
    assert (existing / "existing.txt").read_text() == "existing"
    assert not source.exists()


def test_rh_classifies_task_named_child(organize, tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    broken = root / "broken"
    broken.mkdir()
    child = broken / "archive"
    child.mkdir()
    (child / "item").write_text("data")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "rh\nvideo\n",
    )

    assert rc == 0
    assert (root / "check" / "video" / "broken" / "archive" / "item").is_file()
    assert not child.exists()


def test_rh_prompts_for_ambiguous_category_name(organize, tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    broken = root / "broken"
    broken.mkdir()
    ambiguous = broken / "video"
    ambiguous.mkdir()
    (ambiguous / "item").write_text("data")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "rh\nporn/video\n",
    )

    assert rc == 0
    assert (root / "check" / "porn" / "video" / "broken" / "item").is_file()
    assert not ambiguous.exists()


def test_quit_stops_after_remembering_previous_answers(organize, tmp_path, monkeypatch):
    root = tmp_path / "dump"
    root.mkdir()
    (root / "a-first").write_text("a")
    later = root / "b-second"
    later.write_text("b")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "video\nq\n",
    )

    assert rc == 0
    assert (root / "video" / "a-first").is_file()
    assert later.is_file()
    assert json.loads(choices_path(state).read_text()) == {"a-first": "video"}


def test_default_state_is_under_xdg_state_home(organize, tmp_path, monkeypatch):
    state = tmp_path / "xdg-state"
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    root = tmp_path / "root"
    root.mkdir()
    (root / "item").write_text("data")

    rc = run(organize, monkeypatch, [str(root)], "video\n")

    assert rc == 0
    assert json.loads(choices_path(state).read_text())["item"] == "video"


def test_empty_xdg_state_home_uses_default_state_dir(organize, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_STATE_HOME", "")
    monkeypatch.chdir(tmp_path)
    root = tmp_path / "root"
    root.mkdir()
    (root / "item").write_text("data")

    rc = run(organize, monkeypatch, [str(root)], "video\n")

    assert rc == 0
    state = home / ".local" / "state"
    assert json.loads(choices_path(state).read_text())["item"] == "video"


def test_dry_run_does_not_move_or_remember(organize, tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    item = root / "item"
    item.write_text("data")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        ["--dry-run", str(root), "--state-dir", str(state)],
        "video\n",
    )

    assert rc == 0
    assert item.is_file()
    assert not (root / "video").exists()
    assert not choices_path(state).exists()


def test_tab_completes_target_path(organize, tmp_path):
    root = tmp_path / "dump"
    root.mkdir()
    (root / "item").write_text("data")
    state = tmp_path / "state"

    rc, output = run_pty(
        organize,
        [str(root), "--state-dir", str(state)],
        [b"audio/au\t\n"],
    )

    assert rc == 0, output
    assert (root / "audio" / "audiobooks" / "item").is_file()
    assert not (root / "item").exists()


def test_tab_completes_bare_task_folder(organize, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    broken = root / "broken"
    archive = broken / "archive"
    text = archive / "text"
    text.mkdir(parents=True)
    (text / "article.pdf").write_text("text")
    state = tmp_path / "state"

    rc, output = run_pty(
        organize,
        [str(root), "--state-dir", str(state)],
        [b"rh\n", b"arch\t\n"],
    )

    assert rc == 0, output
    assert (root / "archive" / "text" / "broken" / "article.pdf").is_file()


def test_up_arrow_repeats_previous_answer(organize, tmp_path):
    root = tmp_path / "dump"
    root.mkdir()
    (root / "a-first").write_text("a")
    (root / "b-second").write_text("b")
    state = tmp_path / "state"

    rc, output = run_pty(
        organize,
        [str(root), "--state-dir", str(state)],
        [b"audio/music\n", b"\x1b[A\n"],
    )

    assert rc == 0, output
    assert (root / "audio" / "music" / "a-first").is_file()
    assert (root / "audio" / "music" / "b-second").is_file()
    assert not (root / "a-first").exists()
    assert not (root / "b-second").exists()


def test_task_folder_answer_can_switch_task_from_inside_another_task(
    organize, tmp_path, monkeypatch
):
    root = tmp_path / "d4"
    root.mkdir()
    archive = root / "check" / "broken" / "archive"
    for category in ("projects", "self", "text"):
        (archive / category).mkdir(parents=True)
        (archive / category / "item.txt").write_text(category)
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "rh\narchive\n",
    )

    assert rc == 0
    for category in ("projects", "self", "text"):
        moved = root / "archive" / category / "broken" / "item.txt"
        assert moved.read_text() == category
    assert not archive.exists()


def test_task_folder_reuses_remembered_category_without_duplicating_name(
    organize, tmp_path, monkeypatch
):
    root = tmp_path / "d4"
    root.mkdir()
    archive = root / "check" / "archive"
    for category in ("audio", "text", "video"):
        (archive / category).mkdir(parents=True)
        (archive / category / "incoming.txt").write_text(category)
    existing_audio = root / "archive" / "audio"
    existing_audio.mkdir(parents=True)
    (existing_audio / "existing.txt").write_text("existing")
    state = tmp_path / "state"
    choices_path(state).parent.mkdir(parents=True)
    choices_path(state).write_text(
        json.dumps({"audio": "audio", "text": "text", "video": "video"})
    )

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "archive\n",
    )

    assert rc == 0
    for category in ("audio", "text", "video"):
        destination = root / "archive" / category
        assert (destination / "incoming.txt").read_text() == category
        assert not (destination / category).exists()
    assert (existing_audio / "existing.txt").read_text() == "existing"
    assert not archive.exists()


def test_task_folder_answer_works_without_rh(organize, tmp_path, monkeypatch):
    root = tmp_path / "d4"
    root.mkdir()
    broken = root / "check" / "broken"
    text = broken / "text"
    text.mkdir(parents=True)
    (text / "article.pdf").write_text("text")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "archive\n",
    )

    assert rc == 0
    assert (root / "archive" / "text" / "broken" / "article.pdf").is_file()
    assert not broken.exists()


def test_task_folder_answer_works_for_root_level_directory(
    organize, tmp_path, monkeypatch
):
    root = tmp_path / "root"
    root.mkdir()
    box = root / "box"
    text = box / "text"
    text.mkdir(parents=True)
    (text / "article.pdf").write_text("text")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "archive\n",
    )

    assert rc == 0
    assert (root / "archive" / "text" / "box" / "article.pdf").is_file()
    assert not box.exists()


def test_task_folder_answer_switches_task_inside_rh_directory(
    organize, tmp_path, monkeypatch
):
    root = tmp_path / "d4"
    root.mkdir()
    broken = root / "check" / "broken"
    release = broken / "release"
    text = release / "text"
    text.mkdir(parents=True)
    (text / "article.pdf").write_text("text")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "rh\narchive\n",
    )

    assert rc == 0
    moved = root / "archive" / "text" / "broken" / "release" / "article.pdf"
    assert moved.is_file()
    assert not release.exists()


def test_root_level_seeding_and_downloading_folders_are_ignored(
    organize, tmp_path, monkeypatch
):
    root = tmp_path / "d4"
    root.mkdir()
    seeding = root / "seeding"
    seeding.mkdir()
    (seeding / "active.txt").write_text("seeding")
    downloading = root / "downloading"
    downloading.mkdir()
    (downloading / "active.txt").write_text("downloading")
    loose = root / "loose"
    loose.write_text("data")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "video\n",
    )

    assert rc == 0
    assert (seeding / "active.txt").read_text() == "seeding"
    assert (downloading / "active.txt").read_text() == "downloading"
    assert (root / "check" / "video" / "loose").read_text() == "data"
    assert json.loads(choices_path(state).read_text()) == {"loose": "video"}


def test_empty_folders_are_skipped(organize, tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    empty = root / "empty"
    empty.mkdir()
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "video\n",
    )

    assert rc == 0
    assert empty.is_dir()
    assert not (root / "check").exists()
    assert not choices_path(state).exists()


def test_empty_folders_inside_reversed_directory_are_skipped(
    organize, tmp_path, monkeypatch
):
    root = tmp_path / "root"
    root.mkdir()
    broken = root / "broken"
    empty = broken / "empty"
    empty.mkdir(parents=True)
    item = broken / "item"
    item.mkdir()
    (item / "file.txt").write_text("data")
    state = tmp_path / "state"

    rc = run(
        organize,
        monkeypatch,
        [str(root), "--state-dir", str(state)],
        "rh\nvideo\n",
    )

    assert rc == 0
    assert empty.is_dir()
    assert (root / "check" / "video" / "broken" / "item" / "file.txt").is_file()
    assert json.loads(choices_path(state).read_text()) == {"item": "video"}
