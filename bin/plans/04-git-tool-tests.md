# Plan: Git tool integration tests

## Goal

Test the git commands that inspect or rewrite repository state. These tools are
high-risk because a mistake can lose commits or leave a repository mid-rebase.
All tests must use disposable repositories under `tmp_path`.

## Scope

Python commands:

- `git-edit`
- `git-conflicts`
- `git-diff-blame`
- `git-wip-message`

Fish/shell commands:

- `git-merge-or-rebase`
- `git-rebranch`
- `git-tidy`

## Shared fixtures

Extend `conftest.py` with a `git_repo` fixture and helpers:

- create a repo with `git init -b main`;
- set local `user.name` and `user.email`;
- set deterministic `GIT_AUTHOR_*` and `GIT_COMMITTER_*` values;
- set `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`, and a temporary
  `HOME`;
- provide `run_git(*args, check=True)` returning `CompletedProcess`;
- provide `commit_file(path, content, message)` returning the commit SHA.

Keep dates fixed so commit SHAs and output are stable. Never fetch from a real
remote.

## Work items

### 1. `git_edit_tests.py`

Pure helpers:

- `split_z` and `join_z` for empty, single, multiple, and embedded spaces.
- `chunks` for exact and partial chunk sizes.
- `tree_entry` and `drop_empty_additions` against a temp repo.
- `git_path`, `rev_parse_optional`, and `diff_has_changes` for present and
  missing paths/refs.
- `edit_todo` on a temp sequence-editor file.

Integration tests in temp repos:

1. Edit `HEAD` and keep one of two hunks. Inject `y\nn\n` into the real
   `git add -p` invocation by monkeypatching `subprocess.run` only for that
   call, forwarding every other call unchanged. Assert the commit content,
   that unselected changes remain unstaged, and that the commit message is
   preserved.
2. Edit one path with `<commit>:<path>` and `<commit> <path>` without touching
   that commit's other files.
3. Edit an older non-merge commit. Assert later commits are replayed, the
   unselected changes are stashed/restored, and history remains linear.
4. Edit a root commit.
5. Refuse a merge commit.
6. Refuse a dirty working tree/index.
7. Refuse a binary path and a path unchanged in the target commit.
8. Refuse a path outside the repository and a skip-worktree path.
9. Select nothing; assert the commit is unchanged and any rebase is aborted.
10. Run from a subdirectory and verify path resolution is relative to the
    invocation directory.

After each test, assert the repository has no leftover rebase state, temporary
index, or stash unless the scenario is specifically about a stopped rebase.

### 2. `git_conflicts_tests.py`

Parsing:

- two-way conflicts, diff3 (`|||||||` base) conflicts, multiple conflicts,
  marker widths greater than seven, labels, CRLF line endings, a final line
  without a newline, and malformed/unterminated markers ignored.

Resolution:

- `suggestion` for identical sides, only-ours/only-theirs changes, pure
  additions, both removed, and no suggestion.
- `resolution` for `o`, `t`, `b`, `B`, `a`, and `n`.

Integration:

- create a real merge conflict in a temp repo;
- monkeypatch `read_key` to answer a scripted sequence and set
  `sys.stdin.isatty` as needed;
- resolve ours, theirs, both, neither, skip, undo, and quit;
- assert the file contents and staged/unstaged state with `--no-stage` and the
  default;
- assert a binary file is reported and skipped;
- assert no unmerged paths remain after a complete resolution.

### 3. `git_diff_blame_tests.py`

Cover:

- `HUNK_RE` for omitted counts, zero counts, and malformed hunks.
- `blame_arguments` for revision/contents/porcelain combinations.
- `blame_lines` with a temp repo and a fixture of porcelain output, including
  a failed git command returning `{}`.
- `metadata`, `render_diff`, `changed_paths`, `is_revision`, `is_tracked_path`,
  and `render_path`.
- staged and unstaged diff rendering with old/new line numbers and author
  metadata.

### 4. `git_wip_message_tests.py`

Cover:

- `track_moved` for pure moves, near-identical edits, and unrelated lines.
- `get_diff` parsing of `--name-status -z` output, including renames.
- `get_diff_stats` for normal, binary, and failed diffs.
- `get_diff_line` with a temp repo or captured diff output.
- `format_single_file_message`, `format_files_for_message`, and
  `build_commit_message` for added, deleted, modified, and renamed files.
- `main --staged` in a temp repo with staged changes.

### 5. Fish/shell git wrappers

Create pytest wrappers that invoke `fish` or `bash` with a temp repo and skip
with `pytest.skip` when the interpreter is unavailable.

`git_merge_or_rebase_tests.py`:

- fast-forward/clean merge wins;
- conflicting merge but clean rebase chooses rebase;
- both conflict with `--no-imerge` falls back to a plain merge;
- `--no-fetch` does not contact a remote;
- running outside a work tree exits non-zero.

`git_rebranch_tests.py`:

- stacked branches are rebased and branch pointers preserved;
- `--dry-run` changes nothing;
- unknown option and unknown branch exit non-zero;
- no stacked branches prints the expected message and exits 0.

`git_tidy_tests.py`:

- merged local branches are deleted and unmerged branches kept;
- `--dry-run` changes nothing;
- `--no-fetch` works without a remote;
- non-interactive `-y` and interactive refusal paths;
- outside a work tree exits non-zero.

## Acceptance criteria

- Every new test file passes with `uv run pytest -q <file>`.
- All git operations use temp repositories and deterministic identity/dates.
- No test contacts a network remote.
- Failed or aborted operations leave no rebase, stash, or temporary index
  behind, except where the test intentionally stops a rebase.
- `ruff check` and `ruff format --check` pass on new and changed files.
