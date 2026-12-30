#!/usr/bin/env pytest
"""Tests for git-edit."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import os
import pty
import select
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).with_name("git-edit")
_LOADER = importlib.machinery.SourceFileLoader("git_edit", str(_SCRIPT))
_SPEC = importlib.util.spec_from_loader("git_edit", _LOADER)
assert _SPEC is not None
ge = importlib.util.module_from_spec(_SPEC)
sys.modules["git_edit"] = ge
_LOADER.exec_module(ge)


def numbered() -> str:
    """Return a forty-line file that leaves room for two separate hunks."""
    return "".join(f"line {number}\n" for number in range(1, 41))


def two_hunks() -> str:
    """Return :func:`numbered` with its third and thirty-fifth lines changed."""
    return numbered().replace("line 3\n", "first-change\n").replace("line 35\n", "second-change\n")


def first_hunk_only() -> str:
    """Return :func:`numbered` with only the first change applied."""
    return numbered().replace("line 3\n", "first-change\n")


@pytest.fixture(autouse=True)
def isolated_tempdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep temporary indexes inside the test and assert they are removed."""
    directory = tmp_path / "tmp"
    directory.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(directory))
    yield directory
    assert list(directory.iterdir()) == []


class FakeStdin:
    """A non-terminal stdin backed by in-memory bytes."""

    def __init__(self, data: str) -> None:
        self.buffer = io.BytesIO(data.encode())

    def isatty(self) -> bool:
        return False


def answer_add_p(monkeypatch: pytest.MonkeyPatch, answers: str) -> None:
    """Feed *answers* to git add -p through stdin."""
    monkeypatch.setattr(sys, "stdin", FakeStdin(answers))


def interrupt_at_add_p(monkeypatch: pytest.MonkeyPatch) -> None:
    """Raise KeyboardInterrupt instead of starting the interactive hunk picker."""
    monkeypatch.setattr(sys, "stdin", FakeStdin(""))
    real_run = subprocess.run

    def run(command, *args, **kwargs):
        if (
            isinstance(command, (list, tuple))
            and len(command) >= 2
            and command[0] == "git"
            and command[1] == "add"
            and "-p" in command
        ):
            raise KeyboardInterrupt
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)


def interrupt_after(monkeypatch: pytest.MonkeyPatch, module, expected_args: list[str]) -> None:
    """Run the matching git command for real, then raise KeyboardInterrupt."""
    real_run = module.git_run

    def run(args, **kwargs):
        result = real_run(args, **kwargs)
        if list(args) == expected_args:
            raise KeyboardInterrupt
        return result

    monkeypatch.setattr(module, "git_run", run)


def test_split_z_and_join_z_round_trip() -> None:
    """Empty, single, multiple, and space-containing paths survive NUL framing."""
    assert ge.split_z(b"") == []
    assert ge.split_z(b"one\0") == ["one"]
    assert ge.split_z(b"one\0two words\0") == ["one", "two words"]
    assert ge.join_z([]) == b""
    assert ge.join_z(["one"]) == b"one\0"
    assert ge.join_z(["one", "two words"]) == b"one\0two words\0"
    assert ge.split_z(ge.join_z(["a b", "c"])) == ["a b", "c"]


def test_chunks_yields_exact_and_partial_chunks() -> None:
    """Chunking never drops or duplicates items."""
    assert list(ge.chunks([], 2)) == []
    assert list(ge.chunks([1, 2, 3, 4], 2)) == [[1, 2], [3, 4]]
    assert list(ge.chunks([1, 2, 3, 4, 5], 2)) == [[1, 2], [3, 4], [5]]
    assert list(ge.chunks(range(3), 10)) == [range(3)]


@pytest.mark.parametrize(
    ("line", "action"),
    [
        (b"x\n", "abort"),
        (b"q\n", "abort"),
        (b"Q\n", "finish"),
        (b"y\n", "pass"),
    ],
)
def test_add_patch_action(line: bytes, action: str) -> None:
    """The custom hunk-picker commands have distinct actions."""
    assert ge.add_patch_action(line) == action


@pytest.mark.parametrize("command", [b"x\n", b"q\n"], ids=["x", "q"])
def test_noninteractive_abort_does_not_start_git_add_patch(
    monkeypatch: pytest.MonkeyPatch, command: bytes
) -> None:
    """Non-interactive abort leaves the temporary index untouched."""
    monkeypatch.setattr(sys, "stdin", FakeStdin("y\n" + command.decode()))
    calls = []

    def fake_run(*args, **kwargs):
        calls.append((args, kwargs))

    monkeypatch.setattr(ge.subprocess, "run", fake_run)
    with pytest.raises(KeyboardInterrupt):
        ge.run_add_patch(["add", "-p"], {})

    assert calls == []


def test_noninteractive_finish_declines_remaining_hunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Q becomes git add -p's quit command on a piped stream."""
    monkeypatch.setattr(sys, "stdin", FakeStdin("y\nQ\nn\n"))
    calls = []

    def fake_run(command, *args, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(ge.subprocess, "run", fake_run)
    ge.run_add_patch(["add", "-p"], {})

    assert calls == [
        (
            ["git", "add", "-p"],
            {"env": {}, "input": b"y\nq\n", "check": False},
        )
    ]


def test_noninteractive_abort_leaves_commit_unchanged(
    git_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A piped q aborts a HEAD edit without rewriting the commit."""
    repo = git_repo
    repo.commit_file("file.txt", numbered(), "base")
    target = repo.commit_file("file.txt", two_hunks(), "target")

    answer_add_p(monkeypatch, "y\nq\n")
    assert ge.main(["HEAD"]) == 130

    assert repo.rev_parse() == target
    assert repo.output("status", "--porcelain") == ""


def run_git_edit_in_pty(
    repo, args: list[str], answers: list[bytes]
) -> tuple[int, str]:
    """Run git-edit on a pty and answer each hunk prompt in order."""
    master, slave = pty.openpty()
    env = repo.env
    env.update({"TERM": "dumb", "GIT_PAGER": "cat", "PAGER": "cat"})
    process = subprocess.Popen(
        [sys.executable, str(_SCRIPT), *args],
        cwd=repo.path,
        env=env,
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
        start_new_session=True,
    )
    os.close(slave)
    output = b""
    sent = 0
    deadline = time.monotonic() + 10
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], 0.1)
            if ready:
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                output += chunk
                while sent < len(answers) and output.count(b"]? ") > sent:
                    os.write(master, answers[sent])
                    sent += 1
            if process.poll() is not None:
                while True:
                    ready, _, _ = select.select([master], [], [], 0.05)
                    if not ready:
                        break
                    try:
                        chunk = os.read(master, 4096)
                    except OSError:
                        break
                    if not chunk:
                        break
                    output += chunk
                break
        else:
            pytest.fail(f"git-edit did not finish; output:\n{output.decode(errors='replace')}")
        assert sent == len(answers), output.decode(errors="replace")
        return process.wait(), output.decode(errors="replace")
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        os.close(master)


def test_interactive_q_aborts_and_restores_commit(
    git_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """q at a real terminal prompt aborts without changing the commit."""
    repo = git_repo
    repo.commit_file("file.txt", numbered(), "base")
    target = repo.commit_file("file.txt", two_hunks(), "target")

    returncode, _ = run_git_edit_in_pty(repo, ["HEAD"], [b"q\r"])

    assert returncode == 130
    assert repo.rev_parse() == target
    assert repo.output("status", "--porcelain") == ""


def test_interactive_Q_selects_earlier_hunks_and_declines_the_rest(
    git_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Q keeps earlier choices while finishing the edit in a terminal."""
    repo = git_repo
    repo.commit_file("file.txt", numbered(), "base")
    repo.commit_file("file.txt", two_hunks(), "target")

    returncode, output = run_git_edit_in_pty(repo, ["HEAD"], [b"y\r", b"Q\r"])

    assert returncode == 0
    assert repo.run_git("show", "HEAD:file.txt").stdout == first_hunk_only()
    assert repo.output("status", "--porcelain") == ""
    first_prompt = output.index("]? ") + 3
    assert not output[first_prompt:].startswith("yy")


def test_tree_entry_returns_present_blob_and_empty_for_missing(
    git_repo,
) -> None:
    """tree_entry reports only the requested blob path."""
    git_repo.commit_file("present.txt", "content\n", "base")
    git_repo.commit_file("sub/nested.txt", "nested\n", "nested")
    entry = ge.tree_entry("HEAD", "present.txt", git_repo.env)
    assert b" blob " in entry
    assert entry.endswith(b"\tpresent.txt\0")
    assert ge.tree_entry("HEAD", "missing.txt", git_repo.env) == b""
    assert ge.tree_entry("HEAD", "sub", git_repo.env) == b""


def test_drop_empty_additions_removes_only_intent_to_add(
    git_repo,
) -> None:
    """Intent-to-add entries are removed while real blobs remain staged."""
    git_repo.commit_file("kept.txt", "keep\n", "base")
    empty_blob = git_repo.run_git("hash-object", "-t", "blob", "--stdin", input="").stdout.strip().encode()

    git_repo.file("new.txt").write_text("new\n")
    git_repo.run_git("add", "-N", "--", "new.txt")
    git_repo.file("kept.txt").write_text("changed\n")
    git_repo.run_git("add", "--", "kept.txt")

    ge.drop_empty_additions(["new.txt", "kept.txt"], git_repo.env, empty_blob)

    assert git_repo.output("ls-files", "--", "new.txt") == ""
    assert git_repo.output("ls-files", "--", "kept.txt") == "kept.txt"


def test_git_path_and_rev_parse_optional(git_repo) -> None:
    """Repository marker paths resolve and missing refs return None."""
    git_repo.commit_file("file.txt", "content\n", "base")
    index = ge.git_path("index", git_repo.env)
    assert Path(index).name == "index"
    assert Path(index).exists()

    rebase_path = ge.git_path("rebase-merge", git_repo.env)
    assert Path(rebase_path).name == "rebase-merge"
    assert not Path(rebase_path).exists()

    head = ge.rev_parse_optional("HEAD", git_repo.env)
    assert head == git_repo.rev_parse("HEAD")
    assert ge.rev_parse_optional("refs/heads/does-not-exist", git_repo.env) is None


def test_diff_has_changes_detects_worktree_and_index_edits(git_repo) -> None:
    """Clean trees report no changes, edits report changes, and bad flags raise."""
    git_repo.commit_file("file.txt", "content\n", "base")
    assert not ge.diff_has_changes(["--quiet", "--"], git_repo.env)
    assert not ge.diff_has_changes(["--cached", "--quiet", "--"], git_repo.env)

    git_repo.file("file.txt").write_text("changed\n")
    assert ge.diff_has_changes(["--quiet", "--"], git_repo.env)
    assert not ge.diff_has_changes(["--cached", "--quiet", "--"], git_repo.env)

    git_repo.run_git("add", "file.txt")
    assert not ge.diff_has_changes(["--quiet", "--"], git_repo.env)
    assert ge.diff_has_changes(["--cached", "--quiet", "--"], git_repo.env)

    with pytest.raises(ge.AmeditError):
        ge.diff_has_changes(["--not-a-real-option"], git_repo.env)


def test_edit_todo_marks_only_the_first_pick(tmp_path: Path) -> None:
    """The first pick becomes edit and the remaining todo lines are untouched."""
    todo = tmp_path / "todo"
    todo.write_text("# comment\npick aaaaaaaa first\npick bbbbbbbb second\nexec echo done\n")

    ge.edit_todo(todo)

    assert todo.read_text() == ("# comment\nedit aaaaaaaa first\npick bbbbbbbb second\nexec echo done\n")


def test_edit_todo_without_a_pick_fails(tmp_path: Path) -> None:
    """A todo file without a pick line is rejected."""
    todo = tmp_path / "todo"
    todo.write_text("# nothing to do\n")

    with pytest.raises(ge.AmeditError, match="pick"):
        ge.edit_todo(todo)


def test_editing_head_keeps_one_of_two_hunks(git_repo, monkeypatch: pytest.MonkeyPatch) -> None:
    """Accepting the first hunk stashes the second change."""
    repo = git_repo
    base = repo.commit_file("file.txt", numbered(), "base commit")
    repo.commit_file("file.txt", two_hunks(), "target message")

    answer_add_p(monkeypatch, "y\nn\n\n")
    assert ge.main(["HEAD"]) == 0

    assert repo.rev_parse("HEAD^") == base
    assert repo.run_git("show", "HEAD:file.txt").stdout == first_hunk_only()
    assert repo.file("file.txt").read_text() == first_hunk_only()
    assert repo.output("log", "-1", "--format=%B").strip() == "target message"
    assert repo.run_git("diff", "--cached", "--quiet").returncode == 0

    assert repo.output("status", "--porcelain") == ""
    assert len(repo.stash_entries()) == 1
    assert "second-change" in repo.run_git("stash", "show", "-p").stdout

    assert ge.main(["HEAD"]) == 0
    assert repo.output("status", "--porcelain") == ""


@pytest.mark.parametrize("form", ["colon", "space", "dashdash"])
def test_path_limited_edit_leaves_other_files_alone(git_repo, monkeypatch: pytest.MonkeyPatch, form: str) -> None:
    """<commit>:<path>, <commit> <path>, and <commit> -- <path> all work."""
    repo = git_repo
    repo.commit_file("a.txt", numbered(), "base a")
    repo.commit_file("b.txt", "base b\n", "base b")
    repo.file("a.txt").write_text(two_hunks())
    repo.file("b.txt").write_text("target b\n")
    repo.run_git("add", "a.txt", "b.txt")
    repo.run_git("commit", "-m", "target")
    target = repo.rev_parse()

    answer_add_p(monkeypatch, "y\nn\n\n")
    if form == "colon":
        args = [f"{target}:a.txt"]
    elif form == "space":
        args = [target, "a.txt"]
    else:
        args = [target, "--", "a.txt"]
    assert ge.main(args) == 0

    assert repo.run_git("show", "HEAD:a.txt").stdout == first_hunk_only()
    assert repo.run_git("show", "HEAD:b.txt").stdout == "target b\n"
    assert repo.run_git("show", "HEAD:a.txt").stdout != repo.run_git("show", f"{target}:a.txt").stdout
    assert repo.output("log", "-1", "--format=%B").strip() == "target"
    assert repo.output("status", "--porcelain") == ""
    assert len(repo.stash_entries()) == 1
    assert "second-change" in repo.run_git("stash", "show", "-p").stdout


def test_editing_an_older_commit_replays_later_commits(git_repo, monkeypatch: pytest.MonkeyPatch) -> None:
    """The rewritten commit is replayed under later commits and the rest is stashed."""
    repo = git_repo
    repo.commit_file("file.txt", numbered(), "base")
    target = repo.commit_file("file.txt", two_hunks(), "target")
    later = repo.commit_file("later.txt", "later\n", "later")

    answer_add_p(monkeypatch, "y\nn\n\n")
    assert ge.main([target]) == 0

    assert repo.output("log", "--format=%s", "--reverse").splitlines() == [
        "base",
        "target",
        "later",
    ]
    parents = repo.output("rev-list", "--parents", "HEAD").splitlines()
    assert all(len(line.split()) <= 2 for line in parents)
    assert repo.run_git("show", "HEAD:later.txt").stdout == "later\n"
    assert repo.run_git("show", "HEAD^:file.txt").stdout == first_hunk_only()
    assert repo.run_git("diff", "--quiet", later, "HEAD", check=False).returncode != 0
    assert repo.output("status", "--porcelain") == ""
    assert len(repo.stash_entries()) == 1
    assert "second-change" in repo.run_git("stash", "show", "-p").stdout


def test_editing_a_root_commit(git_repo, monkeypatch: pytest.MonkeyPatch) -> None:
    """A root commit can be rewritten without gaining a parent."""
    repo = git_repo
    repo.commit_file("f.txt", "f\n", "root")
    repo.file("g.txt").write_text("g\n")
    repo.run_git("add", "g.txt")
    repo.run_git("commit", "--amend", "-m", "root")
    target = repo.rev_parse()
    assert repo.output("rev-list", "--parents", "-n", "1", target).count(" ") == 0
    repo.commit_file("later.txt", "later\n", "later")

    answer_add_p(monkeypatch, "y\nn\n\n")
    assert ge.main([target]) == 0

    new_root_line = repo.output("rev-list", "--parents", "-n", "1", "HEAD^")
    assert len(new_root_line.split()) == 1
    assert repo.run_git("show", "HEAD^:f.txt").stdout == "f\n"
    assert repo.run_git("show", "HEAD^:g.txt", check=False).returncode != 0
    assert repo.run_git("show", "HEAD:later.txt").stdout == "later\n"
    assert not repo.file("g.txt").exists()
    assert "g.txt" in repo.run_git("stash", "show", "--include-untracked", "--name-only").stdout
    assert repo.output("log", "--format=%s", "--reverse").splitlines() == [
        "root",
        "later",
    ]
    assert repo.output("status", "--porcelain") == ""


def test_merge_commit_is_refused(git_repo, capsys: pytest.CaptureFixture[str]) -> None:
    """A merge commit cannot be hunk-edited."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")
    repo.run_git("checkout", "-q", "-b", "feature")
    repo.commit_file("feature.txt", "feature\n", "feature")
    repo.run_git("checkout", "-q", "main")
    repo.commit_file("main.txt", "main\n", "main")
    repo.run_git("merge", "--no-ff", "-m", "merge feature", "feature")
    merge = repo.rev_parse()

    assert ge.main(["HEAD"]) == 1

    assert "merge commits are not supported" in capsys.readouterr().err
    assert repo.rev_parse() == merge
    repo.assert_no_transient_state()


@pytest.mark.parametrize("kind", ["unstaged", "staged"])
def test_dirty_worktree_or_index_is_refused(git_repo, capsys: pytest.CaptureFixture[str], kind: str) -> None:
    """Neither unstaged nor staged changes may be present."""
    repo = git_repo
    repo.commit_file("file.txt", "base\n", "base")
    target = repo.commit_file("file.txt", "target\n", "target")
    repo.file("file.txt").write_text("dirty\n")
    if kind == "staged":
        repo.run_git("add", "file.txt")

    assert ge.main(["HEAD"]) == 1

    assert "must be clean" in capsys.readouterr().err
    assert repo.rev_parse() == target
    repo.assert_no_transient_state()


def test_binary_path_is_refused(git_repo, capsys: pytest.CaptureFixture[str]) -> None:
    """A binary path cannot be hunk-selected."""
    repo = git_repo
    repo.commit_file("bin.dat", b"\0base\n", "base")
    target = repo.commit_file("bin.dat", b"\0target\n", "target")

    assert ge.main(["HEAD", "bin.dat"]) == 1

    assert "binary" in capsys.readouterr().err
    assert repo.rev_parse() == target
    repo.assert_no_transient_state()


def test_path_unchanged_in_target_is_refused(git_repo, capsys: pytest.CaptureFixture[str]) -> None:
    """A path that the commit did not change is refused."""
    repo = git_repo
    repo.commit_file("a.txt", "base a\n", "base a")
    repo.commit_file("b.txt", "base b\n", "base b")
    target = repo.commit_file("a.txt", "target a\n", "target a")

    assert ge.main(["HEAD", "b.txt"]) == 1

    assert "has no changes" in capsys.readouterr().err
    assert repo.rev_parse() == target
    repo.assert_no_transient_state()


def test_path_outside_repository_is_refused(git_repo, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Paths resolving above the work tree are refused."""
    repo = git_repo
    repo.commit_file("file.txt", "base\n", "base")
    target = repo.commit_file("file.txt", "target\n", "target")
    outside = tmp_path.parent / f"{tmp_path.name}-outside.txt"
    outside.write_text("outside\n")

    assert ge.main(["HEAD", str(outside)]) == 1

    assert "outside the repository" in capsys.readouterr().err
    assert repo.rev_parse() == target
    repo.assert_no_transient_state()


def test_skip_worktree_path_is_refused(git_repo, capsys: pytest.CaptureFixture[str]) -> None:
    """Skip-worktree paths are not editable."""
    repo = git_repo
    repo.commit_file("file.txt", "base\n", "base")
    target = repo.commit_file("file.txt", "target\n", "target")
    repo.run_git("update-index", "--skip-worktree", "file.txt")

    assert ge.main(["HEAD", "file.txt"]) == 1

    assert "skip-worktree" in capsys.readouterr().err
    assert repo.rev_parse() == target
    repo.assert_no_transient_state()


def test_preserve_tree_rewrites_an_older_commit_with_no_selected_hunks(
    git_repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """With --preserve-tree, declining every hunk still rewrites the commit."""
    repo = git_repo
    repo.commit_file("file.txt", numbered(), "base")
    target = repo.commit_file("file.txt", two_hunks(), "target")
    repo.commit_file("later.txt", "later\n", "later")

    answer_add_p(monkeypatch, "n\nn\nn\n")
    assert ge.main([target, "--preserve-tree"]) == 0

    assert repo.rev_parse() != target
    assert repo.output("log", "--format=%s", "--reverse").splitlines() == [
        "base",
        "target",
        "later",
    ]
    assert repo.run_git("show", "HEAD^:file.txt").stdout == numbered()
    assert repo.file("file.txt").read_text() == two_hunks()
    assert repo.output("status", "--porcelain") == ""
    assert repo.output("ls-files", "-t", "--", "file.txt") == "S file.txt"
    assert "commit unchanged" not in capsys.readouterr().err
    repo.assert_no_transient_state()


def test_preserve_tree_rewrites_head_with_no_selected_hunks(
    git_repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """With --preserve-tree, declining every hunk in HEAD still rewrites it."""
    repo = git_repo
    repo.commit_file("file.txt", numbered(), "base")
    target = repo.commit_file("file.txt", two_hunks(), "target")

    answer_add_p(monkeypatch, "n\nn\nn\n")
    assert ge.main(["HEAD", "--preserve-tree"]) == 0

    assert repo.rev_parse() != target
    assert repo.run_git("diff", "--quiet", "HEAD^", "HEAD", check=False).returncode == 0
    assert repo.file("file.txt").read_text() == two_hunks()
    assert repo.output("status", "--porcelain") == ""
    assert repo.output("ls-files", "-t", "--", "file.txt") == "S file.txt"
    assert "commit unchanged" not in capsys.readouterr().err
    repo.assert_no_transient_state()


def test_preserve_tree_restores_unselected_hunks_and_marks_path_skip_worktree(
    git_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Selected hunks become the commit while the original file stays on disk."""
    repo = git_repo
    repo.commit_file("file.txt", numbered(), "base")
    target = repo.commit_file("file.txt", two_hunks(), "target")

    answer_add_p(monkeypatch, "y\nn\n")
    assert ge.main([target, "--preserve-tree"]) == 0

    assert repo.run_git("show", "HEAD:file.txt").stdout == first_hunk_only()
    assert repo.file("file.txt").read_text() == two_hunks()
    assert repo.output("status", "--porcelain") == ""
    assert repo.output("ls-files", "-t", "--", "file.txt") == "S file.txt"


def test_preserve_tree_preserves_unselected_hunks_across_replayed_commits(
    git_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Selective editing of an older commit restores the original tree."""
    repo = git_repo
    repo.commit_file("file.txt", numbered(), "base")
    target = repo.commit_file("file.txt", two_hunks(), "target")
    repo.commit_file("later.txt", "later\n", "later")

    answer_add_p(monkeypatch, "y\nn\n")
    assert ge.main([target, "--preserve-tree"]) == 0

    assert repo.run_git("show", "HEAD^:file.txt").stdout == first_hunk_only()
    assert repo.file("file.txt").read_text() == two_hunks()
    assert repo.output("status", "--porcelain") == ""
    assert repo.output("ls-files", "-t", "--", "file.txt") == "S file.txt"


def test_preserve_tree_ignores_an_unselected_added_file(
    git_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An added file excluded from the replacement commit becomes local-only."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")
    repo.file("base.txt").write_text("changed\n")
    repo.file("new.txt").write_text("new\n")
    repo.run_git("add", "base.txt", "new.txt")
    repo.run_git("commit", "-m", "target")
    target = repo.rev_parse()

    monkeypatch.setenv("HOME", str(repo.path.parent))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(repo.path.parent / ".config"))
    answer_add_p(monkeypatch, "y\nn\n")
    assert ge.main([target, "--preserve-tree"]) == 0

    assert repo.run_git("show", "HEAD:new.txt", check=False).returncode != 0
    assert repo.file("new.txt").read_text() == "new\n"
    assert repo.run_git("check-ignore", "-q", "new.txt", check=False).returncode == 0
    assert repo.output("status", "--porcelain") == ""


def test_preserve_unselected_keeps_stash_when_apply_would_conflict(
    git_repo,
) -> None:
    """A conflicted restore leaves a clean tree and keeps the stash intact."""
    repo = git_repo
    repo.commit_file("file.txt", "base\n", "base")
    repo.commit_file("file.txt", "amended\n", "amended")
    repo.file("file.txt").write_text("unselected\n")
    repo.run_git("stash", "push", "-m", "unselected")
    stash = repo.rev_parse("refs/stash")
    repo.run_git("rm", "-q", "file.txt")
    repo.run_git("commit", "-m", "delete file")

    with pytest.raises(ge.AmeditError) as excinfo:
        ge.preserve_unselected(repo.env, stash, ["file.txt"])

    assert "history was rewritten" in str(excinfo.value)
    assert stash in str(excinfo.value)
    assert repo.rev_parse("refs/stash") == stash
    assert repo.output("status", "--porcelain") == ""
    assert repo.run_git("show", "HEAD:file.txt", check=False).returncode != 0


def test_preserve_unselected_rolls_back_when_hiding_fails(
    git_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failure after applying the stash restores the clean HEAD state."""
    repo = git_repo
    repo.commit_file("file.txt", "base\n", "base")
    repo.file("file.txt").write_text("changed\n")
    repo.file("new.txt").write_text("new\n")
    repo.run_git(
        "stash", "push", "-u", "-m", "unselected", "--", "file.txt", "new.txt"
    )
    stash = repo.rev_parse("refs/stash")

    monkeypatch.setattr(
        ge,
        "ignore_local_command",
        lambda: [sys.executable, "-c", "raise SystemExit(1)"],
    )
    with pytest.raises(ge.AmeditError) as excinfo:
        ge.preserve_unselected(repo.env, stash, ["file.txt", "new.txt"])

    message = str(excinfo.value)
    assert "remain in stash" in message
    assert stash in message
    assert repo.rev_parse("refs/stash") == stash
    assert repo.output("status", "--porcelain") == ""
    assert repo.file("file.txt").read_text() == "base\n"
    assert not repo.file("new.txt").exists()
    assert not repo.output("ls-files", "-v", "--", "file.txt").startswith("S ")


def test_preserve_unselected_reports_stash_drop_failure(
    git_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A restored tree with a leftover stash is reported clearly."""
    repo = git_repo
    repo.commit_file("file.txt", "base\n", "base")
    repo.file("file.txt").write_text("changed\n")
    repo.run_git("stash", "push", "-m", "unselected")
    stash = repo.rev_parse("refs/stash")

    def fail_drop(env, stash_sha):
        raise ge.AmeditError("drop failed")

    monkeypatch.setattr(ge, "drop_stash", fail_drop)
    with pytest.raises(ge.AmeditError) as excinfo:
        ge.preserve_unselected(repo.env, stash, ["file.txt"])

    message = str(excinfo.value)
    assert "unselected changes were restored" in message
    assert "could not be removed" in message
    assert stash in message
    assert repo.rev_parse("refs/stash") == stash
    assert repo.file("file.txt").read_text() == "changed\n"
    assert repo.output("ls-files", "-v", "--", "file.txt").startswith("S ")


def test_preserve_tree_resolves_rebase_conflict_with_git_conflicts(
    git_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An interactive conflict is resolved and the rebase continues automatically."""
    repo = git_repo
    repo.commit_file("file.txt", numbered(), "base")
    target = repo.commit_file("file.txt", two_hunks(), "target")
    repo.file("file.txt").write_text(
        two_hunks().replace("second-change\n", "later-change\n")
    )
    repo.file("later.txt").write_text("later\n")
    repo.run_git("add", "file.txt", "later.txt")
    repo.run_git("commit", "-m", "later changes same line")
    calls = []

    def resolve(env):
        calls.append(env)
        repo.file("file.txt").write_text(first_hunk_only())
        repo.run_git("add", "file.txt")
        return 0

    monkeypatch.setenv("GIT_EDITOR", "true")
    monkeypatch.setattr(ge, "interactive_terminal", lambda: True)
    monkeypatch.setattr(ge, "run_conflicts", resolve)
    answer_add_p(monkeypatch, "y\nn\n")
    assert ge.main([target, "--preserve-tree"]) == 0

    assert len(calls) == 1
    assert repo.run_git("show", "HEAD^:file.txt").stdout == first_hunk_only()
    assert repo.run_git("show", "HEAD:file.txt").stdout == first_hunk_only()
    assert repo.file("file.txt").read_text() == two_hunks()
    assert repo.output("status", "--porcelain") == ""
    assert repo.output("ls-files", "-t", "--", "file.txt") == "S file.txt"


def test_preserve_tree_leaves_conflicted_rebase_resumable(
    git_repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without an interactive resolver the conflict remains for a later continue."""
    repo = git_repo
    repo.commit_file("file.txt", numbered(), "base")
    target = repo.commit_file("file.txt", two_hunks(), "target")
    repo.file("file.txt").write_text(
        two_hunks().replace("second-change\n", "later-change\n")
    )
    repo.run_git("commit", "-am", "later changes same line")

    monkeypatch.setattr(ge, "interactive_terminal", lambda: False)
    answer_add_p(monkeypatch, "y\nn\n")
    assert ge.main([target, "--preserve-tree"]) == 1

    err = capsys.readouterr().err
    assert "rebase stopped" in err
    assert "git rebase --continue" in err
    assert repo.has_rebase_state()
    repo.run_git("rebase", "--abort")


def test_preserve_tree_ignores_literal_glob_named_file_in_worktree(
    git_repo, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An unselected added file with glob characters is excluded literally."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")
    linked = tmp_path / "linked"
    repo.run_git("worktree", "add", "-q", "-b", "side", str(linked))
    linked_repo = type(repo)(linked)
    linked_repo.file("base.txt").write_text("changed\n")
    linked_repo.file("*.txt").write_text("glob file\n")
    linked_repo.run_git("add", "base.txt", "*.txt")
    linked_repo.run_git("commit", "-m", "target")
    target = linked_repo.rev_parse()
    monkeypatch.chdir(linked)

    answer_add_p(monkeypatch, "n\ny\n")
    assert ge.main([target, "--preserve-tree"]) == 0

    assert linked_repo.run_git("show", "HEAD:base.txt").stdout == "changed\n"
    assert "*.txt" not in linked_repo.output(
        "ls-tree", "-r", "--name-only", "HEAD"
    ).splitlines()
    assert linked_repo.file("*.txt").read_text() == "glob file\n"
    assert linked_repo.output("status", "--porcelain") == ""
    assert linked_repo.git_path("info/exclude").read_text().splitlines()[-1] == r"\*.txt"


def test_preserve_tree_handles_unselected_rename_paths(
    git_repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both sides of an unselected rename are restored and hidden."""
    repo = git_repo
    repo.file("old.txt").write_text(numbered())
    repo.file("other.txt").write_text("base\n")
    repo.run_git("add", "old.txt", "other.txt")
    repo.run_git("commit", "-m", "base")
    repo.run_git("mv", "old.txt", "new.txt")
    repo.file("new.txt").write_text(two_hunks())
    repo.file("other.txt").write_text("changed\n")
    repo.run_git("add", "-A")
    repo.run_git("commit", "-m", "target")
    target = repo.rev_parse()

    # Unselect the rename's addition and deletion, keep the unrelated edit.
    answer_add_p(monkeypatch, "n\nn\ny\n")
    assert ge.main([target, "--preserve-tree"]) == 0

    assert repo.run_git("show", "HEAD:old.txt").stdout == numbered()
    assert "new.txt" not in repo.output(
        "ls-tree", "-r", "--name-only", "HEAD"
    ).splitlines()
    assert repo.run_git("show", "HEAD:other.txt").stdout == "changed\n"
    assert not repo.file("old.txt").exists()
    assert repo.file("new.txt").read_text() == two_hunks()
    assert repo.output("status", "--porcelain") == ""
    assert repo.output("ls-files", "-t", "--", "old.txt") == "S old.txt"
    assert repo.run_git("check-ignore", "-q", "new.txt", check=False).returncode == 0


def test_selecting_nothing_drops_path_changes_from_head(
    git_repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Declining every hunk removes that path from HEAD but keeps the edit."""
    repo = git_repo
    repo.commit_file("file.txt", "base\n", "base file")
    base = repo.commit_file("other.txt", "base\n", "base other")
    repo.file("file.txt").write_text("base\ndoc line\n")
    repo.file("other.txt").write_text("changed\n")
    repo.run_git("add", "file.txt", "other.txt")
    repo.run_git("commit", "-m", "target")

    answer_add_p(monkeypatch, "n\n")
    assert ge.main(["HEAD", "--", "file.txt"]) == 0

    assert repo.rev_parse("HEAD^") == base
    assert repo.run_git("show", "HEAD:file.txt").stdout == "base\n"
    assert repo.run_git("show", "HEAD:other.txt").stdout == "changed\n"
    assert repo.file("file.txt").read_text() == "base\n"
    assert repo.run_git("status", "--porcelain").stdout == ""
    assert "dropped" in capsys.readouterr().err
    assert len(repo.stash_entries()) == 1
    assert "doc line" in repo.run_git("stash", "show", "-p").stdout


def test_selecting_nothing_drops_all_changes_from_head(
    git_repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Declining every hunk leaves an empty HEAD commit and keeps the edit."""
    repo = git_repo
    repo.commit_file("file.txt", "base\n", "base")
    target = repo.commit_file("file.txt", "target\n", "target")

    answer_add_p(monkeypatch, "n\n")
    assert ge.main(["HEAD"]) == 0

    assert repo.rev_parse("HEAD^") == repo.rev_parse(f"{target}^")
    assert repo.run_git("diff", "--quiet", "HEAD^", "HEAD", check=False).returncode == 0
    assert repo.output("log", "-1", "--format=%s") == "target"
    assert repo.file("file.txt").read_text() == "base\n"
    assert repo.run_git("status", "--porcelain").stdout == ""
    assert "dropped" in capsys.readouterr().err
    assert len(repo.stash_entries()) == 1
    assert "target\n" in repo.run_git("stash", "show", "-p").stdout


def test_selecting_nothing_drops_older_path_changes(git_repo, monkeypatch: pytest.MonkeyPatch) -> None:
    """Declining every hunk rewrites the older commit and replays later commits."""
    repo = git_repo
    repo.commit_file("file.txt", numbered(), "base")
    target = repo.commit_file("file.txt", two_hunks(), "target")
    repo.commit_file("later.txt", "later\n", "later")

    answer_add_p(monkeypatch, "n\nn\nn\n")
    assert ge.main([target, "--", "file.txt"]) == 0

    assert repo.output("log", "--format=%s", "--reverse").splitlines() == [
        "base",
        "target",
        "later",
    ]
    assert repo.run_git("show", "HEAD^:file.txt").stdout == numbered()
    assert repo.run_git("show", "HEAD:later.txt").stdout == "later\n"
    assert repo.file("file.txt").read_text() == numbered()
    assert repo.run_git("status", "--porcelain").stdout == ""
    assert len(repo.stash_entries()) == 1
    assert "second-change" in repo.run_git("stash", "show", "-p").stdout


def test_selecting_nothing_drops_an_added_file_from_head(git_repo, monkeypatch: pytest.MonkeyPatch) -> None:
    """Declining a new file's hunks removes it from the commit, not the disk."""
    repo = git_repo
    repo.commit_file("base.txt", "base\n", "base")
    repo.commit_file("new.txt", "new\n", "add")

    answer_add_p(monkeypatch, "n\n")
    assert ge.main(["HEAD", "--", "new.txt"]) == 0

    assert repo.run_git("show", "HEAD:new.txt", check=False).returncode != 0
    assert repo.file("new.txt").read_text() == "new\n"
    assert repo.run_git("status", "--porcelain").stdout == "?? new.txt\n"
    repo.assert_no_transient_state()


def test_path_is_relative_to_invocation_directory(git_repo, monkeypatch: pytest.MonkeyPatch) -> None:
    """Running from a subdirectory resolves the path from that directory."""
    repo = git_repo
    repo.commit_file("sub/a.txt", numbered(), "base a")
    repo.commit_file("b.txt", "base b\n", "base b")
    repo.file("sub/a.txt").write_text(two_hunks())
    repo.file("b.txt").write_text("target b\n")
    repo.run_git("add", "sub/a.txt", "b.txt")
    repo.run_git("commit", "-m", "target")

    monkeypatch.chdir(repo.file("sub"))
    answer_add_p(monkeypatch, "y\nn\n\n")
    assert ge.main(["HEAD", "a.txt"]) == 0

    assert repo.run_git("show", "HEAD:sub/a.txt").stdout == first_hunk_only()
    assert repo.run_git("show", "HEAD:b.txt").stdout == "target b\n"
    assert repo.output("log", "-1", "--format=%B").strip() == "target"
    assert repo.run_git("status", "--porcelain").stdout == ""
    assert len(repo.stash_entries()) == 1
    assert "second-change" in repo.run_git("stash", "show", "-p").stdout


def test_interrupt_at_add_p_restores_original_history(
    git_repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Ctrl-C at the hunk picker aborts the rebase and leaves no traceback."""
    repo = git_repo
    repo.commit_file("file.txt", numbered(), "base")
    target = repo.commit_file("file.txt", two_hunks(), "target")
    repo.commit_file("later.txt", "later\n", "later")
    before = repo.rev_parse()

    interrupt_at_add_p(monkeypatch)
    assert ge.main([target]) == 130

    err = capsys.readouterr().err
    assert "interrupted" in err
    assert "Traceback" not in err
    assert repo.rev_parse() == before
    assert repo.output("status", "--porcelain") == ""
    repo.assert_no_transient_state()


def test_interrupt_after_amend_keeps_edit_and_resumable_rebase(
    git_repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Ctrl-C after the amend keeps the new commit and a rebase that can finish."""
    repo = git_repo
    repo.commit_file("file.txt", numbered(), "base")
    target = repo.commit_file("file.txt", two_hunks(), "target")
    repo.commit_file("later.txt", "later\n", "later")

    answer_add_p(monkeypatch, "y\nn\n\n")
    interrupt_after(monkeypatch, ge, ["commit", "--amend", "--allow-empty", "-C", "HEAD"])
    assert ge.main([target]) == 130

    err = capsys.readouterr().err
    assert "git rebase --continue" in err
    assert "git rebase --abort" in err
    assert repo.has_rebase_state()
    assert repo.run_git("show", "HEAD:file.txt").stdout == first_hunk_only()
    assert repo.run_git("diff", "--cached", "--quiet").returncode == 0
    assert "second-change" in repo.run_git("diff", "--", "file.txt").stdout

    repo.run_git("stash", "push", "-m", "unselected")
    assert repo.run_git("rebase", "--continue").returncode == 0
    assert repo.output("log", "--format=%s", "--reverse").splitlines() == [
        "base",
        "target",
        "later",
    ]
    assert repo.run_git("show", "HEAD^:file.txt").stdout == first_hunk_only()
    repo.run_git("stash", "pop")
    assert "second-change" in repo.file("file.txt").read_text()


def test_interrupt_after_rebase_continue_names_the_stash(
    git_repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Ctrl-C once the rebase finished reports the stash holding unselected hunks."""
    repo = git_repo
    repo.commit_file("file.txt", numbered(), "base")
    target = repo.commit_file("file.txt", two_hunks(), "target")
    repo.commit_file("later.txt", "later\n", "later")

    answer_add_p(monkeypatch, "y\nn\n\n")
    interrupt_after(monkeypatch, ge, ["rebase", "--continue"])
    assert ge.main([target]) == 130

    err = capsys.readouterr().err
    stash = repo.rev_parse("refs/stash")
    assert stash in err
    assert "git stash apply" in err
    assert not repo.has_rebase_state()
    assert repo.run_git("show", "HEAD^:file.txt").stdout == first_hunk_only()

    repo.run_git("stash", "pop")
    assert "second-change" in repo.file("file.txt").read_text()


def test_interrupt_after_amend_in_head_edit_leaves_changes_unstaged(
    git_repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Ctrl-C after amending HEAD syncs the index so unselected hunks are unstaged."""
    repo = git_repo
    repo.commit_file("file.txt", numbered(), "base")
    repo.commit_file("file.txt", two_hunks(), "target")

    answer_add_p(monkeypatch, "y\nn\n\n")
    interrupt_after(monkeypatch, ge, ["commit", "--amend", "--allow-empty", "-C", "HEAD"])
    assert ge.main(["HEAD"]) == 130

    err = capsys.readouterr().err
    assert "amended" in err
    assert repo.run_git("show", "HEAD:file.txt").stdout == first_hunk_only()
    assert repo.run_git("diff", "--cached", "--quiet").returncode == 0
    assert "second-change" in repo.run_git("diff", "--", "file.txt").stdout
    assert not repo.has_rebase_state()
    repo.assert_no_transient_state()


def test_interrupt_before_validation_leaves_staged_changes_alone(
    git_repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An interrupt during the early checks must not reset a dirty index."""
    repo = git_repo
    repo.commit_file("file.txt", "base\n", "base")
    repo.file("file.txt").write_text("staged\n")
    repo.run_git("add", "file.txt")

    def interrupt(args, env):
        raise KeyboardInterrupt

    monkeypatch.setattr(ge, "diff_has_changes", interrupt)
    assert ge.main(["HEAD"]) == 130

    assert "interrupted" in capsys.readouterr().err
    assert repo.output("diff", "--cached", "--name-only") == "file.txt"
    assert repo.file("file.txt").read_text() == "staged\n"
