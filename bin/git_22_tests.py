#!/usr/bin/env pytest
"""Tests for the fish ``22`` wrapper around ``git copy``."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FUNCTION = ROOT.parent / ".config" / "fish" / "functions" / "22.fish"


def copy_setup(
    repo, tmp_path: Path
) -> tuple[Path, Path, dict[str, str]]:
    """Return a fish runner that calls ``22``, its destination, and the env."""
    destination = tmp_path.parent / f"{tmp_path.name}-dest"
    destination.mkdir()
    destination.joinpath(".keep").write_text("")
    result = repo.run_git("init", "-q", "-b", "main", str(destination))
    assert result.returncode == 0
    runner = tmp_path.parent / f"{tmp_path.name}-run.fish"
    runner.write_text(f'source "{FUNCTION}"\n22 "{destination}"\n')
    env = repo.env
    env["PATH"] = f"{ROOT}{os.pathsep}{env['PATH']}"
    return runner, destination, env


def subjects(repo, destination: Path) -> list[str]:
    return repo.output(
        "-C", str(destination), "log", "--reverse", "--format=%s"
    ).splitlines()


def test_22_copies_all_history_when_the_cursor_is_missing(
    git_repo, run_fish, tmp_path: Path
) -> None:
    """The first run has no refs/copy ref and still copies every commit."""
    repo = git_repo
    repo.commit_file("a.txt", "one\n", "one")
    repo.commit_file("a.txt", "two\n", "two")
    runner, destination, env = copy_setup(repo, tmp_path)

    result = run_fish(str(runner), cwd=repo.path, env=env, input="a\n")

    assert result.returncode == 0, result.stderr
    assert subjects(repo, destination) == ["one", "two"]
    assert repo.rev_parse(f"refs/copy/{destination.name}") == repo.rev_parse()


def test_22_copies_only_commits_after_the_cursor(
    git_repo, run_fish, tmp_path: Path
) -> None:
    """The ref written by the first run limits the next copy."""
    repo = git_repo
    repo.commit_file("a.txt", "one\n", "one")
    runner, destination, env = copy_setup(repo, tmp_path)
    assert (
        run_fish(str(runner), cwd=repo.path, env=env, input="a\n").returncode == 0
    )
    repo.commit_file("a.txt", "two\n", "two")

    result = run_fish(str(runner), cwd=repo.path, env=env, input="a\n")

    assert result.returncode == 0, result.stderr
    assert subjects(repo, destination) == ["one", "two"]
    assert repo.rev_parse(f"refs/copy/{destination.name}") == repo.rev_parse()
