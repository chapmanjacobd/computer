#!/usr/bin/env pytest
# 0BSD (BSD Zero Clause)

"""Tests for run.plans."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

from conftest import GitRepo

SCRIPT = Path(__file__).with_name("run.plans")

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("git") is None,
    reason="bash and git are required to test run.plans",
)

# A fake coding agent. It reads the plan path from the prompt, optionally
# changes a file in the repository, and exits with a configurable status.
FAKE_AGENT = """#!/usr/bin/env bash
set -u

prompt="${!#}"
plan=$(printf '%s\\n' "$prompt" |
    sed -n 's/^Read and follow the plan at \\(.*\\) (absolute path)\\.$/\\1/p')
if [ -z "$plan" ]; then
    printf 'fake agent: no plan path in prompt\\n' >&2
    exit 3
fi
printf '%s\\n' "$plan" >> "$FAKE_AGENT_LOG"

if [ -n "${FAKE_AGENT_PROMPT_LOG:-}" ]; then
    printf '%s\\n' "$prompt" >> "$FAKE_AGENT_PROMPT_LOG"
fi

counter=0
if [ -f "$FAKE_AGENT_COUNTER" ]; then
    counter=$(cat "$FAKE_AGENT_COUNTER")
fi
counter=$((counter + 1))
printf '%s\\n' "$counter" > "$FAKE_AGENT_COUNTER"

status=${FAKE_AGENT_EXIT:-0}
if [ "${FAKE_AGENT_FAIL_FIRST:-0}" = 1 ] && [ "$counter" -eq 1 ]; then
    status=1
fi

if [ -n "${FAKE_AGENT_CREATE:-}" ]; then
    if [ "$status" -eq 0 ] || [ "${FAKE_AGENT_CREATE_ON_FAIL:-0}" = 1 ]; then
        mkdir -p "$(dirname "$FAKE_AGENT_CREATE")"
        printf 'agent output for %s\\n' "$(basename "$plan")" \\
            >> "$FAKE_AGENT_CREATE"
    fi
fi

exit "$status"
"""


@dataclass
class FakeAgent:
    """Paths used by the fake agent for its executable and bookkeeping."""

    path: Path
    log: Path
    counter: Path

    @property
    def calls(self) -> list[str]:
        """Return the plan paths the agent was asked to implement."""
        if not self.log.exists():
            return []
        return self.log.read_text().splitlines()


@pytest.fixture
def fake_agent(tmp_path_factory: pytest.TempPathFactory) -> FakeAgent:
    """Create an executable fake agent outside any test repository."""
    directory = tmp_path_factory.mktemp("fake-agent")
    path = directory / "fake-agent"
    path.write_text(FAKE_AGENT)
    path.chmod(0o755)
    return FakeAgent(
        path=path, log=directory / "calls.log", counter=directory / "count"
    )


def run_plans(
    repo: GitRepo,
    agent: FakeAgent,
    *args: str,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run run.plans in *repo* with the fake agent and return the result."""
    merged = repo.env
    merged["PWD"] = str(repo.path)
    merged["FAKE_AGENT_LOG"] = str(agent.log)
    merged["FAKE_AGENT_COUNTER"] = str(agent.counter)
    if env is not None:
        merged.update(env)

    return subprocess.run(
        ["bash", str(SCRIPT), *args, "--", str(agent.path)],
        cwd=repo.path,
        env=merged,
        text=True,
        capture_output=True,
        check=False,
    )


def commit_subjects(repo: GitRepo) -> list[str]:
    """Return commit subjects newest first, or an empty list before HEAD exists."""
    result = repo.run_git("log", "--format=%s", check=False)
    if result.returncode != 0:
        return []
    return result.stdout.splitlines()


def status_lines(repo: GitRepo) -> list[str]:
    """Return porcelain status lines, including every untracked file."""
    result = repo.run_git("status", "--porcelain", "--untracked-files=all", check=False)
    return result.stdout.splitlines()


def make_plans(repo: GitRepo, *names: str) -> list[Path]:
    """Create plans in *names* order and return their absolute paths."""
    plans_dir = repo.path / "plans"
    plans_dir.mkdir(exist_ok=True)
    paths = []
    for name in names:
        path = plans_dir / name
        path.write_text(f"# Plan: {name}\n")
        paths.append(path)
    return paths


def test_missing_plans_directory_refuses(
    git_repo: GitRepo, fake_agent: FakeAgent
) -> None:
    result = run_plans(git_repo, fake_agent)

    assert result.returncode != 0
    assert "no plans directory" in result.stderr
    assert fake_agent.calls == []
    assert commit_subjects(git_repo) == []
    assert status_lines(git_repo) == []


def test_empty_plans_directory_exits_zero(
    git_repo: GitRepo, fake_agent: FakeAgent
) -> None:
    (git_repo.path / "plans").mkdir()

    result = run_plans(git_repo, fake_agent)

    assert result.returncode == 0, result.stderr
    assert "No plan files found" in result.stdout
    assert fake_agent.calls == []
    assert commit_subjects(git_repo) == []
    assert status_lines(git_repo) == []


def test_readme_in_plans_is_not_a_plan(
    git_repo: GitRepo, fake_agent: FakeAgent
) -> None:
    (plan,) = make_plans(git_repo, "implement.md")
    readme = git_repo.file("plans/README.md")
    readme.write_text("# Plans\n")
    output = git_repo.file("agent-output.txt")

    result = run_plans(
        git_repo,
        fake_agent,
        "--commit",
        env={"FAKE_AGENT_CREATE": str(output)},
    )

    assert result.returncode == 0, result.stderr
    assert fake_agent.calls == [str(plan)]
    assert commit_subjects(git_repo) == ["implement.md"]
    assert (
        "README.md"
        not in git_repo.output("show", "--name-only", "--format=", "HEAD").splitlines()
    )
    assert status_lines(git_repo) == ["?? plans/README.md"]


def test_plans_directory_with_only_readme_exits_zero(
    git_repo: GitRepo, fake_agent: FakeAgent
) -> None:
    (git_repo.path / "plans").mkdir()
    (git_repo.path / "plans" / "README.md").write_text("# Plans\n")

    result = run_plans(git_repo, fake_agent)

    assert result.returncode == 0, result.stderr
    assert "No plan files found" in result.stdout
    assert fake_agent.calls == []
    assert commit_subjects(git_repo) == []
    assert status_lines(git_repo) == ["?? plans/README.md"]


def test_single_plan_commits_plan_and_agent_changes(
    git_repo: GitRepo, fake_agent: FakeAgent
) -> None:
    (plan,) = make_plans(git_repo, "implement.md")
    output = git_repo.file("agent-output.txt")

    result = run_plans(
        git_repo,
        fake_agent,
        "--commit",
        env={"FAKE_AGENT_CREATE": str(output)},
    )

    assert result.returncode == 0, result.stderr
    assert commit_subjects(git_repo) == ["implement.md"]
    assert status_lines(git_repo) == []
    assert fake_agent.calls == [str(plan)]

    changed = [
        line
        for line in git_repo.output(
            "show", "--name-only", "--format=", "HEAD"
        ).splitlines()
        if line
    ]
    assert changed == ["agent-output.txt", "plans/implement.md"]
    assert output.read_text() == "agent output for implement.md\n"
    assert plan.read_text() == "# Plan: implement.md\n"


def test_ignored_plan_file_is_left_out_of_the_commit(
    git_repo: GitRepo, fake_agent: FakeAgent
) -> None:
    git_repo.commit_file(".gitignore", "/plans\n", "ignore plans")
    (plan,) = make_plans(git_repo, "implement.md")
    output = git_repo.file("agent-output.txt")

    result = run_plans(
        git_repo,
        fake_agent,
        "--commit",
        env={"FAKE_AGENT_CREATE": str(output)},
    )

    assert result.returncode == 0, result.stderr
    assert "ignored" not in result.stderr
    assert fake_agent.calls == [str(plan)]
    assert commit_subjects(git_repo) == ["implement.md", "ignore plans"]
    assert status_lines(git_repo) == []
    assert git_repo.output("ls-files", "plans") == ""

    changed = [
        line
        for line in git_repo.output(
            "show", "--name-only", "--format=", "HEAD"
        ).splitlines()
        if line
    ]
    assert changed == ["agent-output.txt"]
    assert output.read_text() == "agent output for implement.md\n"


def test_two_plans_are_processed_in_filename_order(
    git_repo: GitRepo, fake_agent: FakeAgent
) -> None:
    second, first = make_plans(git_repo, "02-second.md", "01-first.md")
    output = git_repo.file("agent-output.txt")

    result = run_plans(
        git_repo,
        fake_agent,
        "--commit",
        env={"FAKE_AGENT_CREATE": str(output)},
    )

    assert result.returncode == 0, result.stderr
    assert commit_subjects(git_repo) == ["02-second.md", "01-first.md"]
    assert fake_agent.calls == [str(first), str(second)]
    assert status_lines(git_repo) == []
    assert git_repo.output("ls-files", "plans").splitlines() == [
        "plans/01-first.md",
        "plans/02-second.md",
    ]
    assert output.read_text() == (
        "agent output for 01-first.md\nagent output for 02-second.md\n"
    )


def test_default_leaves_changes_for_the_agent(
    git_repo: GitRepo, fake_agent: FakeAgent
) -> None:
    (plan,) = make_plans(git_repo, "implement.md")
    output = git_repo.file("agent-output.txt")

    result = run_plans(
        git_repo,
        fake_agent,
        env={"FAKE_AGENT_CREATE": str(output)},
    )

    assert result.returncode == 0, result.stderr
    assert fake_agent.calls == [str(plan)]
    assert commit_subjects(git_repo) == []
    assert output.read_text() == "agent output for implement.md\n"
    assert "?? agent-output.txt" in status_lines(git_repo)
    assert "?? plans/implement.md" in status_lines(git_repo)
    assert "Summary: 1 plan(s) processed, 0 failure(s)" in result.stdout


def test_default_allows_dirty_index_and_worktree(
    git_repo: GitRepo, fake_agent: FakeAgent
) -> None:
    (plan,) = make_plans(git_repo, "implement.md")
    staged = git_repo.file("staged.txt")
    staged.write_text("staged\n")
    git_repo.run_git("add", "--", "staged.txt")
    git_repo.file("untracked.txt").write_text("untracked\n")
    output = git_repo.file("agent-output.txt")

    result = run_plans(
        git_repo,
        fake_agent,
        env={"FAKE_AGENT_CREATE": str(output)},
    )

    assert result.returncode == 0, result.stderr
    assert fake_agent.calls == [str(plan)]
    assert commit_subjects(git_repo) == []
    assert "A  staged.txt" in status_lines(git_repo)
    assert "?? untracked.txt" in status_lines(git_repo)


def test_default_prompt_does_not_forbid_agent_commits(
    git_repo: GitRepo, fake_agent: FakeAgent
) -> None:
    make_plans(git_repo, "implement.md")
    prompt_log = git_repo.file("prompt.log")

    result = run_plans(
        git_repo,
        fake_agent,
        env={"FAKE_AGENT_PROMPT_LOG": str(prompt_log)},
    )

    assert result.returncode == 0, result.stderr
    assert "Do not run git commit" not in prompt_log.read_text()


def test_commit_prompt_forbids_agent_commits(
    git_repo: GitRepo, fake_agent: FakeAgent
) -> None:
    make_plans(git_repo, "implement.md")
    prompt_log = git_repo.file("prompt.log")

    result = run_plans(
        git_repo,
        fake_agent,
        "--commit",
        env={"FAKE_AGENT_PROMPT_LOG": str(prompt_log)},
    )

    assert result.returncode == 0, result.stderr
    assert "Do not run git commit or git push" in prompt_log.read_text()


def test_staged_index_refuses_and_changes_nothing(
    git_repo: GitRepo, fake_agent: FakeAgent
) -> None:
    make_plans(git_repo, "one.md")
    staged = git_repo.file("staged.txt")
    staged.write_text("staged\n")
    git_repo.run_git("add", "--", "staged.txt")

    before = status_lines(git_repo)
    result = run_plans(git_repo, fake_agent, "--commit")

    assert result.returncode != 0
    assert "staged changes" in result.stderr
    assert fake_agent.calls == []
    assert commit_subjects(git_repo) == []
    assert status_lines(git_repo) == before


@pytest.mark.parametrize("dirty_kind", ["tracked", "untracked"])
def test_dirty_worktree_outside_plans_refuses(
    git_repo: GitRepo, fake_agent: FakeAgent, dirty_kind: str
) -> None:
    make_plans(git_repo, "one.md")
    if dirty_kind == "tracked":
        git_repo.commit_file("tracked.txt", "base\n", "base")
        git_repo.file("tracked.txt").write_text("changed\n")
        expected_subject = "base"
        expected_status = " M tracked.txt"
    else:
        git_repo.file("untracked.txt").write_text("new\n")
        expected_subject = None
        expected_status = "?? untracked.txt"

    before = status_lines(git_repo)
    assert expected_status in before

    result = run_plans(git_repo, fake_agent, "--commit")

    assert result.returncode != 0
    assert "Uncommitted changes outside the plans directory" in result.stderr
    assert expected_status in result.stderr
    assert fake_agent.calls == []
    assert commit_subjects(git_repo) == (
        [expected_subject] if expected_subject is not None else []
    )
    assert status_lines(git_repo) == before


def test_agent_failure_without_changes_stops_by_default(
    git_repo: GitRepo, fake_agent: FakeAgent
) -> None:
    first, _second = make_plans(git_repo, "01-first.md", "02-second.md")

    result = run_plans(git_repo, fake_agent, env={"FAKE_AGENT_EXIT": "1"})

    assert result.returncode == 1
    assert fake_agent.calls == [str(first)]
    assert commit_subjects(git_repo) == []
    assert f"Agent failed for {first.name}" in result.stderr
    assert "Stopping. Use --keep-going" in result.stderr
    assert status_lines(git_repo) == [
        "?? plans/01-first.md",
        "?? plans/02-second.md",
    ]


def test_agent_failure_without_changes_keep_going(
    git_repo: GitRepo, fake_agent: FakeAgent
) -> None:
    first, second = make_plans(git_repo, "01-first.md", "02-second.md")
    output = git_repo.file("agent-output.txt")

    result = run_plans(
        git_repo,
        fake_agent,
        "--keep-going",
        "--commit",
        env={
            "FAKE_AGENT_FAIL_FIRST": "1",
            "FAKE_AGENT_CREATE": str(output),
        },
    )

    assert result.returncode == 1
    assert fake_agent.calls == [str(first), str(second)]
    assert commit_subjects(git_repo) == ["02-second.md"]
    assert f"Agent failed for {first.name}" in result.stderr
    assert "Stopping. Use --keep-going" not in result.stderr
    assert output.read_text() == "agent output for 02-second.md\n"
    assert status_lines(git_repo) == ["?? plans/01-first.md"]


def test_agent_failure_with_changes_stops_even_with_keep_going(
    git_repo: GitRepo, fake_agent: FakeAgent
) -> None:
    first, _second = make_plans(git_repo, "01-first.md", "02-second.md")
    output = git_repo.file("agent-output.txt")

    result = run_plans(
        git_repo,
        fake_agent,
        "--keep-going",
        "--commit",
        env={
            "FAKE_AGENT_FAIL_FIRST": "1",
            "FAKE_AGENT_CREATE": str(output),
            "FAKE_AGENT_CREATE_ON_FAIL": "1",
        },
    )

    assert result.returncode == 1
    assert fake_agent.calls == [str(first)]
    assert commit_subjects(git_repo) == []
    assert "left changes in the working tree" in result.stderr
    assert "?? agent-output.txt" in status_lines(git_repo)
    assert "?? plans/02-second.md" in status_lines(git_repo)
    assert output.read_text() == "agent output for 01-first.md\n"


def test_plan_without_changes_creates_no_commit(
    git_repo: GitRepo, fake_agent: FakeAgent
) -> None:
    (plan,) = make_plans(git_repo, "noop.md")

    result = run_plans(git_repo, fake_agent, "--commit")

    assert result.returncode == 0, result.stderr
    assert fake_agent.calls == [str(plan)]
    assert commit_subjects(git_repo) == []
    assert "No changes after noop.md" in result.stdout
    assert status_lines(git_repo) == ["?? plans/noop.md"]


def make_fake_opencode(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[Path, Path, Path]:
    """Create fake opencode and opencode.steer commands and return bin/logs."""
    directory = tmp_path_factory.mktemp("fake-opencode")
    (directory / "opencode").write_text(
        """#!/usr/bin/env bash
set -u
printf '%s\\0' "$@" > "$FAKE_OPENCODE_DIRECT_LOG"
exit "${FAKE_OPENCODE_EXIT:-0}"
"""
    )
    (directory / "opencode.steer").write_text(
        """#!/usr/bin/env bash
set -u
printf '%s\\0' "$@" > "$FAKE_OPENCODE_STEER_LOG"
exit "${FAKE_OPENCODE_EXIT:-0}"
"""
    )
    (directory / "opencode").chmod(0o755)
    (directory / "opencode.steer").chmod(0o755)
    direct_log = directory / "direct.log"
    steer_log = directory / "steer.log"
    return directory, direct_log, steer_log


def read_nul_args(path: Path) -> list[str]:
    """Return NUL-delimited arguments recorded by a fake command."""
    if not path.exists():
        return []
    return [item.decode() for item in path.read_bytes().split(b"\0") if item]


@pytest.mark.parametrize(
    ("command", "interactive"),
    [
        (["opencode", "mini", "--model", "m"], True),
        (["opencode", "--model", "m"], True),
        (["opencode", "run", "--auto"], False),
    ],
)
def test_opencode_interactive_commands_use_steer_wrapper(
    git_repo: GitRepo,
    tmp_path_factory: pytest.TempPathFactory,
    command: list[str],
    interactive: bool,
) -> None:
    make_plans(git_repo, "implement.md")
    directory, direct_log, steer_log = make_fake_opencode(tmp_path_factory)
    env = {
        "PATH": f"{directory}{os.pathsep}{os.environ['PATH']}",
        "FAKE_OPENCODE_DIRECT_LOG": str(direct_log),
        "FAKE_OPENCODE_STEER_LOG": str(steer_log),
    }

    result = subprocess.run(
        ["bash", str(SCRIPT), "--", *command],
        cwd=git_repo.path,
        env={**git_repo.env, "PWD": str(git_repo.path), **env},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    if interactive:
        args = read_nul_args(steer_log)
        assert args[0].startswith("You are implementing a plan file")
        assert args[1] == "--"
        assert args[2:] == command
        assert read_nul_args(direct_log) == []
    else:
        args = read_nul_args(direct_log)
        assert args[: len(command) - 1] == command[1:]
        assert args[-1].startswith("You are implementing a plan file")
        assert read_nul_args(steer_log) == []


def test_plans_path_outside_repository_refuses(
    git_repo: GitRepo,
    fake_agent: FakeAgent,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    make_plans(git_repo, "one.md")

    # git resolves the symlink to the real repository, but bash keeps the
    # caller-supplied PWD, so run.plans sees an absolute plans path outside it.
    outside = tmp_path_factory.mktemp("outside")
    link = outside / "repo-link"
    link.symlink_to(git_repo.path)

    result = run_plans(git_repo, fake_agent, env={"PWD": str(link)})

    assert result.returncode != 0
    assert "plans directory must be inside the repository" in result.stderr
    assert fake_agent.calls == []
    assert commit_subjects(git_repo) == []
    assert status_lines(git_repo) == ["?? plans/one.md"]
