#!/usr/bin/env pytest
"""Tests for git-squash-fixups."""

from __future__ import annotations

import os

import pytest


def fixup_repo(repo) -> str:
    """Create base, target, and ``fixup! target`` commits; return the base SHA."""
    repo.commit_file("file.txt", "one\n", "base")
    repo.commit_file("file.txt", "one\ntwo\n", "target")
    repo.commit_file("file.txt", "one\ntwo\nthree\n", "fixup! target")
    return repo.rev_parse("HEAD~2")


def test_apply_squashes_the_fixup_into_its_target(git_repo, load_script) -> None:
    """--apply folds the fixup, keeps a backup branch, and removes the temp one."""
    sf = load_script("git-squash-fixups")
    repo = git_repo
    base = fixup_repo(repo)

    assert sf.main([base, "--apply", "--yes"]) == 0

    assert repo.output("log", "--format=%s").splitlines() == ["target", "base"]
    assert repo.file("file.txt").read_text() == "one\ntwo\nthree\n"
    assert repo.output("status", "--porcelain") == ""
    assert repo.output("branch", "--list", "backup/squash-fixups-*").strip() != ""
    assert repo.output("branch", "--list", "tmp/squash-fixups-*").strip() == ""
    repo.assert_no_transient_state()


def interrupt_inside_the_rebase(sf):
    """Emulate Ctrl-C by stopping a real rebase and then interrupting."""

    def run(plan, temp_commits, sign_mode):
        env = os.environ.copy()
        env["GIT_SEQUENCE_EDITOR"] = "sed -i '0,/^pick /s//edit /'"
        sf.git(["rebase", "--interactive", "--no-autostash", plan.base.sha], env=env)
        raise KeyboardInterrupt

    return run


def test_interrupt_during_rebase_restores_the_branch_and_names_the_backup(
    git_repo, load_script, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    """An interrupted rewrite aborts the rebase, restores the checkout, and exits 130."""
    sf = load_script("git-squash-fixups")
    repo = git_repo
    base = fixup_repo(repo)
    original = repo.rev_parse()

    monkeypatch.setattr(sf, "run_rebase", interrupt_inside_the_rebase(sf))
    assert sf.main([base, "--apply", "--yes"]) == 130

    err = capsys.readouterr().err
    assert "backup branch: backup/squash-fixups-" in err
    assert "git reset --hard backup/squash-fixups-" in err
    assert "Traceback" not in err

    assert repo.rev_parse() == original
    assert repo.output("status", "--porcelain") == ""
    assert not repo.has_rebase_state()
    assert repo.output("branch", "--list", "tmp/squash-fixups-*").strip() == ""
    assert repo.output("branch", "--list", "backup/squash-fixups-*").strip() != ""
    repo.assert_no_transient_state()
