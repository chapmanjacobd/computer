#!/usr/bin/env pytest
"""Tests for git-ignore-local."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import pytest

from conftest import GitRepo

SCRIPT = Path(__file__).with_name("git-ignore-local")


def run_ignore(
    repo: GitRepo, *args: str, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Run git-ignore-local in *repo* or *cwd*."""
    return subprocess.run(
        [str(SCRIPT), *args],
        cwd=cwd if cwd is not None else repo.path,
        env=repo.env,
        text=True,
        capture_output=True,
        check=False,
    )


def excluded_lines(repo: GitRepo) -> list[str]:
    """Return the non-comment lines in this repository's local exclude."""
    path = repo.git_path("info/exclude")
    return [
        line
        for line in path.read_text(encoding="utf-8", errors="surrogateescape").splitlines()
        if line and not line.startswith("#")
    ]


def test_local_pattern_is_added_and_matches_untracked_files(git_repo: GitRepo) -> None:
    """A default argument is appended as a gitignore pattern."""
    result = run_ignore(git_repo, "*.log")

    assert result.returncode == 0, result.stderr
    assert excluded_lines(git_repo) == ["*.log"]
    assert git_repo.run_git("check-ignore", "-q", "app.log", check=False).returncode == 0
    assert git_repo.run_git("check-ignore", "-q", "app.txt", check=False).returncode == 1


def test_git_subcommand_dispatch_finds_script(git_repo: GitRepo) -> None:
    """`git ignore-local` resolves the helper through PATH."""
    env = git_repo.env
    env["PATH"] = f"{SCRIPT.parent}:{env.get('PATH', '')}"
    result = subprocess.run(
        ["git", "ignore-local", "notes.txt"],
        cwd=git_repo.path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert excluded_lines(git_repo) == ["notes.txt"]


def test_literal_mode_escapes_globs_comments_and_spaces(git_repo: GitRepo) -> None:
    """-F matches only the literal filename instead of interpreting it."""
    names = ["*.log", "#comment", "!keep", "a[1].txt", "trail "]
    for name in names:
        git_repo.file(name).write_text("x\n")

    result = run_ignore(git_repo, "-F", "--", *names)

    assert result.returncode == 0, result.stderr
    for name in names:
        assert git_repo.run_git("check-ignore", "-q", name, check=False).returncode == 0
    assert git_repo.run_git("check-ignore", "-q", "other.log", check=False).returncode == 1
    assert git_repo.run_git("check-ignore", "-q", "a.txt", check=False).returncode == 1


def test_repeated_arguments_are_not_duplicated(git_repo: GitRepo) -> None:
    """Running the helper again updates the exclude file only once."""
    assert run_ignore(git_repo, "build/").returncode == 0
    assert run_ignore(git_repo, "build/").returncode == 0
    assert run_ignore(git_repo, "build/", "build/").returncode == 0
    assert excluded_lines(git_repo) == ["build/"]


def test_relative_paths_are_anchored_to_the_repository_root(git_repo: GitRepo) -> None:
    """A path given from a subdirectory is stored repo-relative."""
    directory = git_repo.file("sub/dir")
    directory.mkdir(parents=True)

    result = run_ignore(git_repo, "cache.bin", cwd=directory)

    assert result.returncode == 0, result.stderr
    assert excluded_lines(git_repo) == ["sub/dir/cache.bin"]
    assert git_repo.run_git(
        "check-ignore", "-q", "sub/dir/cache.bin", check=False
    ).returncode == 0
    assert git_repo.run_git("check-ignore", "-q", "cache.bin", check=False).returncode == 1


def test_literal_added_file_is_ignored_in_a_linked_worktree(
    git_repo: GitRepo, tmp_path: Path
) -> None:
    """Linked worktrees write to the shared exclude file."""
    git_repo.commit_file("base.txt", "base\n", "base")
    worktree = tmp_path / "linked"
    git_repo.run_git("worktree", "add", "-q", "-b", "side", str(worktree))
    (worktree / "new.txt").write_text("new\n")

    result = subprocess.run(
        [str(SCRIPT), "-F", "new.txt"],
        cwd=worktree,
        env=git_repo.env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert excluded_lines(git_repo) == [r"new.txt"]
    check = subprocess.run(
        ["git", "check-ignore", "-q", "new.txt"],
        cwd=worktree,
        env=git_repo.env,
        check=False,
    )
    assert check.returncode == 0


def test_path_outside_the_repository_is_refused(git_repo: GitRepo) -> None:
    """Absolute paths outside the worktree are not written to exclude."""
    with tempfile.TemporaryDirectory() as directory:
        outside = Path(directory) / "outside.txt"
        outside.write_text("x\n")

        result = run_ignore(git_repo, "-F", str(outside))

    assert result.returncode == 1
    assert "outside the repository" in result.stderr
    assert excluded_lines(git_repo) == []


def test_not_inside_a_repository_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Running outside a worktree reports an error."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    outside = tmp_path / "not-a-repo"
    outside.mkdir()

    result = subprocess.run(
        [str(SCRIPT), "file.txt"],
        cwd=outside,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 1
    assert "not a git repository" in result.stderr.lower()
