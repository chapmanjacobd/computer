#!/usr/bin/env pytest
"""Tests for git-ignore."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import pytest

from conftest import GitRepo

SCRIPT = Path(__file__).with_name("git-ignore")


def run_ignore(
    repo: GitRepo, *args: str, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Run git-ignore in *repo* or *cwd*."""
    return subprocess.run(
        [str(SCRIPT), *args],
        cwd=cwd if cwd is not None else repo.path,
        env=repo.env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_root_anchored_path_is_added_and_matches(git_repo: GitRepo) -> None:
    """A path is stored in the shared root .gitignore."""
    result = run_ignore(git_repo, "build/cache.txt")

    assert result.returncode == 0, result.stderr
    assert git_repo.file(".gitignore").read_text() == "/build/cache.txt\n"
    assert (
        git_repo.run_git(
            "check-ignore", "-q", "build/cache.txt", check=False
        ).returncode
        == 0
    )
    assert (
        git_repo.run_git(
            "check-ignore", "-q", "other/cache.txt", check=False
        ).returncode
        == 1
    )


def test_relative_paths_are_resolved_from_a_subdirectory(git_repo: GitRepo) -> None:
    """A path given from a subdirectory is stored relative to the root."""
    directory = git_repo.file("sub/dir")
    directory.mkdir(parents=True)

    result = run_ignore(git_repo, "cache.bin", cwd=directory)

    assert result.returncode == 0, result.stderr
    assert git_repo.file(".gitignore").read_text() == "/sub/dir/cache.bin\n"


def test_literal_mode_escapes_gitignore_syntax(git_repo: GitRepo) -> None:
    """-F makes metacharacters and special prefixes literal."""
    names = ["*.log", "#comment", "!keep", "a[1].txt", "trail "]
    for name in names:
        git_repo.file(name).write_text("x\n")

    result = run_ignore(git_repo, "-F", "--", *names)

    assert result.returncode == 0, result.stderr
    assert (
        git_repo.run_git("check-ignore", "-q", "--", "*.log", check=False).returncode
        == 0
    )
    assert (
        git_repo.run_git("check-ignore", "-q", "--", "#comment", check=False).returncode
        == 0
    )
    assert (
        git_repo.run_git("check-ignore", "-q", "--", "!keep", check=False).returncode
        == 0
    )
    assert (
        git_repo.run_git(
            "check-ignore", "-q", "--", "other.log", check=False
        ).returncode
        == 1
    )
    assert (
        git_repo.run_git("check-ignore", "-q", "--", "a.txt", check=False).returncode
        == 1
    )


def test_repeated_paths_are_not_duplicated(git_repo: GitRepo) -> None:
    """Running the helper repeatedly updates .gitignore only once."""
    assert run_ignore(git_repo, "build/").returncode == 0
    assert run_ignore(git_repo, "build/").returncode == 0
    assert run_ignore(git_repo, "build/", "build/").returncode == 0

    assert git_repo.file(".gitignore").read_text() == "/build/\n"


def test_tracked_path_prints_safe_untracking_commands(git_repo: GitRepo) -> None:
    """A tracked path remains indexed while removal commands are suggested."""
    git_repo.commit_file("tracked file.txt", "content\n", "tracked file")

    result = run_ignore(git_repo, "tracked file.txt")

    assert result.returncode == 0, result.stderr
    path = str(git_repo.file("tracked file.txt"))
    assert result.stdout == (f"git reset -- '{path}'\ngit rm --cached -- '{path}'\n")
    assert git_repo.output("ls-files", "--", "tracked file.txt") == "tracked file.txt"


def test_existing_gitignore_content_is_preserved(git_repo: GitRepo) -> None:
    """New rules are appended without altering existing content."""
    git_repo.file(".gitignore").write_text("# existing\n/*.log")

    result = run_ignore(git_repo, "cache.txt")

    assert result.returncode == 0, result.stderr
    assert git_repo.file(".gitignore").read_text() == "# existing\n/*.log\n/cache.txt\n"


def test_outside_repository_is_refused(git_repo: GitRepo) -> None:
    """Absolute paths outside the worktree are not written."""
    with tempfile.TemporaryDirectory() as directory:
        outside = Path(directory) / "outside.txt"
        outside.write_text("x\n")

        result = run_ignore(git_repo, "-F", str(outside))

    assert result.returncode == 1
    assert "outside the repository" in result.stderr
    assert not git_repo.file(".gitignore").exists()


def test_not_inside_repository_fails(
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
