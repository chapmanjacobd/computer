# Plan: Filesystem integration tests

## Goal

Add tests for commands that copy, move, merge, or delete real files. The main
objective is safety: prove that constraints are honored and that a failed or
partial operation does not destroy data unexpectedly.

## Scope

Add test files for:

- `folder.goal`
- `files.goal`
- `folders.merge.common.py`
- `folders.mv.merge.common.py`
- `cp.settled.py`

Use real temporary directory trees. Avoid mocking the filesystem unless the
production code itself calls an external process that is hard to run.

## Conventions

- Use `tmp_path` for every test; never operate on the repository contents.
- Use `load_script` from the shared `conftest.py`.
- Prefer small trees with explicit file contents and sizes.
- Check both source and destination state, not only the return value.
- Monkeypatch external process helpers only when needed; record calls and
  assert their arguments.
- Do not commit.

## Work items

### 1. `folder_goal_tests.py`

Cover:

- `parse_constraint` and `combine_constraints` for exact, `+`, `-`, and
  percentage range syntax.
- `get_file_info` and `scan_directory` for files, nested folders, empty
  folders, and missing paths.
- `group_by_folders` for folders that cross size and duration thresholds.
- `sort_folders` for `bitrate`, `size`, `duration`, and `name`, including
  reverse ordering.
- `move_folder` with a real temp source and fresh destination.
- `main` with a temp backing directory and staging directory:
  - a folder that meets the constraint is moved;
  - a folder that does not meet it stays put;
  - a missing backing directory exits non-zero;
  - the staging directory is created when absent.

If `processes.cmd` is inconvenient, monkeypatch it to a recorded fake and add
one separate real-operation test for `move_folder`.

### 2. `files_goal_tests.py`

Mirror the folder tests for files:

- constraint parsing and combining;
- `get_file_info`, `scan_directory`, and `sort_files`;
- `move_file` with a real temp file;
- `main` with matching and non-matching constraints;
- missing backing directory behavior.

Verify that a moved file is removed from staging and present in backing, and
that non-matching files are untouched.

### 3. `folders_merge_common_tests.py`

Build `argparse.Namespace` values directly. Cover:

- `get_all_folders` skips hidden folders and `--exclude` matches
  case-insensitively; empty folders are excluded.
- `get_folder_stats` counts nested files and handles unreadable paths without
  raising.
- `is_descendant` for direct children, deeper descendants, prefix lookalikes,
  and siblings.
- `find_duplicate_folders`:
  - shallowest location becomes the destination;
  - descendants of an already-selected merge group are skipped;
  - `min_count`, `max_count`, `min_size`, `max_size`, `max_total_count`, and
    `max_total_size` filters;
  - fewer than two folders after filtering produces no group.
- `merge_folders` with nested subdirectories, empty directories, and files that
  already exist at the destination.
- `make_rank_decile_func` for empty, uniform, and uneven distributions.

Do not run the interactive `main`; test the functions it calls.

### 4. `folders_mv_merge_common_tests.py`

Cover:

- `get_all_folders` and `get_folder_stats` with nested source/destination trees.
- `find_matching_folders` for one-to-one matches, missing matches, and
  duplicates.
- `merge_folders` for nested files, conflicts, and dry-run behavior if the
  command supports it.
- The non-interactive parts of `main` with temp paths.

Assert that source and destination contents match the intended merge rules and
that unrelated folders are untouched.

### 5. `cp_settled_tests.py`

Cover the `Dirmon` state machine without running the infinite loop:

- instantiate with `debounce=0`, `dir_linger=0`, empty log/state lists, and
  `keep_ptn`/`ign_ptn` as needed;
- first scan records files but does not copy before debounce expires;
- a file becomes ready after its mtime and size stay stable;
- copy mode keeps the source; move mode removes it;
- an ignored file is never copied;
- a kept-pattern directory is not removed;
- an empty directory is removed only after `dir_linger`;
- a changed file is copied again after its mtime or size changes;
- state files receive pending and busy names, and the idle state file is
  touched;
- `no_atomic=True` takes the copy-and-delete path.

Use a fake clock via `monkeypatch` if needed so the tests do not sleep. Add a
small test for `hashfile`, `copyfile`, and `unix2iso` as well.

## Acceptance criteria

- Each suite passes with `uv run pytest -q <file>`.
- Tests assert source and destination state after both success and failure.
- No test sleeps for real time; use `debounce=0` or a fake clock.
- No test writes outside `tmp_path`.
- Statement coverage for `folders.merge.common.py`,
  `folders.mv.merge.common.py`, `folder.goal`, and `files.goal` is at least
  75%; coverage for `cp.settled.py` focuses on `Dirmon.check_once`,
  `walkdir`, `hashfile`, and `copyfile` rather than the CLI.
- `ruff check` and `ruff format --check` pass on new and changed files.
