#!/usr/bin/env pytest
"""Integration tests for the git-abort and git-continue fish wrappers."""

from __future__ import annotations

# State markers the wrappers look for. Directories are rebase/sequencer state;
# the rest are files written for a single operation.
MARKERS = (
    "rebase-merge",
    "rebase-apply",
    "sequencer",
    "CHERRY_PICK_HEAD",
    "REVERT_HEAD",
    "MERGE_HEAD",
)


def operation_state(repo) -> list[str]:
    """Return the operation markers that are still present."""
    git_dir = repo.git_dir()
    return [marker for marker in MARKERS if (git_dir / marker).exists()]


def run_script(run_fish, repo, script: str):
    """Run a wrapper in *repo* with a non-interactive editor."""
    env = repo.env
    env["GIT_EDITOR"] = "true"
    return run_fish(script, cwd=repo.path, env=env)


def resolve(repo, content: str = "resolved\n") -> None:
    """Write and stage the conflict resolution for f.txt."""
    repo.file("f.txt").write_text(content)
    repo.run_git("add", "f.txt")


def diverge(repo) -> str:
    """Create conflicting main/other changes and return main's tip."""
    repo.commit_file("f.txt", "base\n", "base")
    repo.run_git("checkout", "-q", "-b", "other")
    repo.commit_file("f.txt", "other\n", "other change")
    repo.run_git("checkout", "-q", "main")
    return repo.commit_file("f.txt", "main\n", "main change")


def make_am_conflict(repo) -> str:
    """Start a conflicting git am and return the pre-am HEAD."""
    repo.commit_file("f.txt", "base\n", "base")
    repo.run_git("checkout", "-q", "-b", "other")
    repo.commit_file("f.txt", "other\n", "other change")
    patch = repo.run_git("format-patch", "-1", "--stdout").stdout
    repo.run_git("checkout", "-q", "main")
    head = repo.commit_file("f.txt", "main\n", "main change")

    result = repo.run_git("am", input=patch, check=False)
    assert result.returncode != 0
    return head


def make_revert_conflict(repo) -> str:
    """Start a conflicting revert and return the pre-revert HEAD."""
    repo.commit_file("f.txt", "base\n", "base")
    repo.commit_file("f.txt", "a\n", "a")
    head = repo.commit_file("f.txt", "b\n", "b")

    result = repo.run_git("revert", "HEAD~1", check=False)
    assert result.returncode != 0
    return head


def test_abort_merge(git_repo, run_fish) -> None:
    """Aborting a conflicted merge restores the pre-merge commit."""
    repo = git_repo
    head = diverge(repo)
    repo.run_git("merge", "other", check=False)
    assert operation_state(repo) == ["MERGE_HEAD"]

    result = run_script(run_fish, repo, "git-abort")

    assert result.returncode == 0, result.stderr
    assert repo.rev_parse() == head
    assert operation_state(repo) == []


def test_abort_cherry_pick(git_repo, run_fish) -> None:
    """Aborting a conflicted cherry-pick restores the previous commit."""
    repo = git_repo
    head = diverge(repo)
    repo.run_git("cherry-pick", "other", check=False)
    assert operation_state(repo) == ["CHERRY_PICK_HEAD"]

    result = run_script(run_fish, repo, "git-abort")

    assert result.returncode == 0, result.stderr
    assert repo.rev_parse() == head
    assert operation_state(repo) == []


def test_abort_revert(git_repo, run_fish) -> None:
    """Aborting a conflicted revert restores the previous commit."""
    repo = git_repo
    head = make_revert_conflict(repo)
    assert operation_state(repo) == ["REVERT_HEAD"]

    result = run_script(run_fish, repo, "git-abort")

    assert result.returncode == 0, result.stderr
    assert repo.rev_parse() == head
    assert operation_state(repo) == []


def test_abort_rebase_merge_backend(git_repo, run_fish) -> None:
    """Aborting a merge-backed rebase restores the original branch tip."""
    repo = git_repo
    head = diverge(repo)
    repo.run_git("rebase", "--merge", "other", check=False)
    assert operation_state(repo) == ["rebase-merge"]

    result = run_script(run_fish, repo, "git-abort")

    assert result.returncode == 0, result.stderr
    assert repo.rev_parse() == head
    assert operation_state(repo) == []


def test_abort_rebase_apply_backend(git_repo, run_fish) -> None:
    """Aborting an apply-backed rebase must not be treated as git am."""
    repo = git_repo
    head = diverge(repo)
    repo.run_git("rebase", "--apply", "other", check=False)
    assert operation_state(repo) == ["rebase-apply"]
    assert (repo.git_path("rebase-apply") / "rebasing").exists()
    assert not (repo.git_path("rebase-apply") / "applying").exists()

    result = run_script(run_fish, repo, "git-abort")

    assert result.returncode == 0, result.stderr
    assert repo.rev_parse() == head
    assert operation_state(repo) == []


def test_abort_am(git_repo, run_fish) -> None:
    """Aborting a conflicted git am is distinguished from a rebase."""
    repo = git_repo
    head = make_am_conflict(repo)
    assert operation_state(repo) == ["rebase-apply"]
    assert (repo.git_path("rebase-apply") / "applying").exists()

    result = run_script(run_fish, repo, "git-abort")

    assert result.returncode == 0, result.stderr
    assert repo.rev_parse() == head
    assert operation_state(repo) == []


def test_abort_with_nothing_in_progress(git_repo, run_fish) -> None:
    """With no operation state, abort reports it instead of running git."""
    repo = git_repo
    repo.commit_file("f.txt", "base\n", "base")
    head = repo.rev_parse()

    result = run_script(run_fish, repo, "git-abort")

    assert result.returncode == 1
    assert "no rebase, am, revert, cherry-pick, or merge in progress" in result.stderr
    assert repo.rev_parse() == head


def test_continue_merge(git_repo, run_fish) -> None:
    """Continuing a resolved merge creates the merge commit."""
    repo = git_repo
    diverge(repo)
    repo.run_git("merge", "other", check=False)
    resolve(repo)

    result = run_script(run_fish, repo, "git-continue")

    assert result.returncode == 0, result.stderr
    assert len(repo.output("rev-list", "--parents", "-n", "1", "HEAD").split()) == 3
    assert repo.file("f.txt").read_text() == "resolved\n"
    assert operation_state(repo) == []


def test_continue_cherry_pick(git_repo, run_fish) -> None:
    """Continuing a resolved cherry-pick commits the picked change."""
    repo = git_repo
    diverge(repo)
    repo.run_git("cherry-pick", "other", check=False)
    resolve(repo)

    result = run_script(run_fish, repo, "git-continue")

    assert result.returncode == 0, result.stderr
    assert repo.output("log", "-1", "--format=%s") == "other change"
    assert repo.file("f.txt").read_text() == "resolved\n"
    assert operation_state(repo) == []


def test_continue_revert(git_repo, run_fish) -> None:
    """Continuing a resolved revert creates the revert commit."""
    repo = git_repo
    make_revert_conflict(repo)
    resolve(repo)

    result = run_script(run_fish, repo, "git-continue")

    assert result.returncode == 0, result.stderr
    assert repo.output("log", "-1", "--format=%s") == 'Revert "a"'
    assert repo.file("f.txt").read_text() == "resolved\n"
    assert operation_state(repo) == []


def test_continue_rebase_merge_backend(git_repo, run_fish) -> None:
    """Continuing a merge-backed rebase finishes it on top of the target."""
    repo = git_repo
    diverge(repo)
    repo.run_git("rebase", "--merge", "other", check=False)
    resolve(repo)

    result = run_script(run_fish, repo, "git-continue")

    assert result.returncode == 0, result.stderr
    assert repo.run_git("merge-base", "--is-ancestor", "other", "HEAD").returncode == 0
    assert repo.output("log", "-1", "--format=%s") == "main change"
    assert repo.file("f.txt").read_text() == "resolved\n"
    assert operation_state(repo) == []


def test_continue_rebase_apply_backend(git_repo, run_fish) -> None:
    """Continuing an apply-backed rebase uses rebase, not am."""
    repo = git_repo
    diverge(repo)
    repo.run_git("rebase", "--apply", "other", check=False)
    assert (repo.git_path("rebase-apply") / "rebasing").exists()
    resolve(repo)

    result = run_script(run_fish, repo, "git-continue")

    assert result.returncode == 0, result.stderr
    assert repo.run_git("merge-base", "--is-ancestor", "other", "HEAD").returncode == 0
    assert repo.output("log", "-1", "--format=%s") == "main change"
    assert repo.file("f.txt").read_text() == "resolved\n"
    assert operation_state(repo) == []


def test_continue_am(git_repo, run_fish) -> None:
    """Continuing a resolved git am applies the patch."""
    repo = git_repo
    make_am_conflict(repo)
    assert (repo.git_path("rebase-apply") / "applying").exists()
    resolve(repo)

    result = run_script(run_fish, repo, "git-continue")

    assert result.returncode == 0, result.stderr
    assert repo.output("log", "-1", "--format=%s") == "other change"
    assert repo.file("f.txt").read_text() == "resolved\n"
    assert operation_state(repo) == []


def test_continue_with_nothing_in_progress(git_repo, run_fish) -> None:
    """With no operation state, continue reports it instead of running git."""
    repo = git_repo
    repo.commit_file("f.txt", "base\n", "base")
    head = repo.rev_parse()

    result = run_script(run_fish, repo, "git-continue")

    assert result.returncode == 1
    assert "no rebase, am, revert, cherry-pick, or merge in progress" in result.stderr
    assert repo.rev_parse() == head
