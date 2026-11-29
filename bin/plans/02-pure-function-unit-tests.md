# Plan: Pure-function unit tests

## Goal

Add fast, deterministic unit tests for commands whose core logic is pure text,
number, or binary parsing. These tests should not touch the network, hardware,
the user's home directory, or a live database.

## Scope

Add test files for:

- `stats`
- `gitconfig.format.py`
- `torrent.dedupe.by.quality`
- `files.modified.hist`
- `files.similar`
- `btrfs.snapshots.diff.py`

Do not change production behavior unless a test exposes a real bug. If it
does, keep the fix minimal and make the test demonstrate the bug first.

## Conventions

- Use the `load_script` fixture added in plan 01.
- Name tests `<script_name>_tests.py`, replacing dots and hyphens with
  underscores.
- Prefer table-driven `pytest.mark.parametrize` tests.
- Use `hypothesis` only for invariants over large input spaces.
- Use `tmp_path`, `capsys`, and `monkeypatch`; never the real home directory.
- Do not commit.

## Work items

### 1. `stats_tests.py`

Cover:

- `read_values`: field selection, blank/malformed lines, comment skipping,
  exponent and signed numbers, multiple files.
- `geometric_mean`: zero, positive, negative with odd/even counts, empty input
  behavior if defined.
- `harmonic_mean`: zero and mixed signs.
- `calculate`: odd/even median, single and multiple modes, mode truncation at
  `MAX_MODE_VALUES`, sum/min/max/stdev.
- `number_text`, `stat_text`, `selected_stats`, `delimiter`, `shell_value`,
  and `print_shell` using `capsys`.

Add one hypothesis invariant for non-empty positive values: `min <= avg <= max`
and `sum` equals `math.fsum(values)`.

### 2. `gitconfig_format_tests.py`

Cover:

- `normalize_header`: `[core]`, mixed case, `[remote "origin"]`,
  `[remote.origin]`, inline comments, and invalid headers raising `ValueError`.
- `format_text`: section/key indentation, `key=value` to `key = value`,
  comments and values kept verbatim, blank-line collapsing, trailing whitespace,
  bare keys, and repeated calls being idempotent.
- `semantic_dump` and `main --check` with temp git-config files. Use the real
  `git config --file ... --list --null`; no repository is required.
- A `--check` file that changes representation but not semantics exits 0, and
  a file that changes semantics exits non-zero.

Add a hypothesis round-trip test: formatting the output of `format_text`
produces the same output again.

### 3. `torrent_dedupe_by_quality_tests.py`

Cover:

- `prioritize_resolution` for all quality tokens, case-insensitivity, and paths
  with no quality marker.
- `extract_base_name` for episodes, multi-part releases, and names with dots.
- `group_episodes` for ordered and unordered inputs.
- `seep` for path ordering and duplicate suppression.
- `cluster_paths` and `dedupe_database` with a small temporary SQLite database
  and a minimal fake `args` namespace.

Keep the fixtures as raw filename lists so regressions are easy to read.

### 4. `files_modified_hist_tests.py`

Cover:

- `positive_int`, `split_paths`, `quartile`, and `format_timestamp` with
  boundary timestamps.
- `print_chart` and `print_outliers` using `capsys`.
- `find_files` with a monkeypatched subprocess that returns representative
  `fd` output, including spaces and non-ASCII paths.

Avoid asserting exact chart whitespace beyond the meaningful labels and bar
direction.

### 5. `files_similar_tests.py`

Cover:

- `jaccard_similarity`: identical, disjoint, empty, and partial overlap.
- `hash_file` and `process_file` on files smaller than one chunk, exactly one
  chunk, and multiple chunks.
- `find_similar_files` with a hand-built hash map and a threshold boundary.
- `yield_files` with files, directories, and duplicate paths.
- `worker_count` for rotational and non-rotational storage using monkeypatched
  probes.

Use temp files with explicit sizes so chunk counts are deterministic.

### 6. `btrfs_snapshots_diff_tests.py`

Build a small in-test Btrfs send-stream writer:

- 17-byte header: `struct.pack("<12scI", b"btrfs-stream", b"\0", 1)`.
- command header: `struct.pack("<IHI", payload_length, command_id, 0)`.
- TLV attributes: `struct.pack("<HH", attr_id, length)` plus the payload.

Use the command and attribute name lists already in `BtrfsStream` to look up
numeric IDs. Cover:

- valid streams containing `MKFILE`, `MKDIR`, `RENAME`, `SYMLINK`, `UTIMES`,
  `TRUNCATE`, `WRITE`, `SUBVOL`, and `SET_XATTR`;
- `decode(bogus=True)` adding the synthetic `renamed_from` command;
- invalid magic, short header, unknown command, and unexpected attribute order
  raising `ValueError`;
- `time_str` for known epochs.

Keep the helper local to the test file unless another test needs it.

## Acceptance criteria

- Every new test file passes on its own with `uv run pytest -q <file>`.
- No test performs network access or reads outside `tmp_path`.
- Statement coverage for `stats`, `gitconfig.format.py`, and
  `torrent.dedupe.by.quality` is at least 80%; for `btrfs.snapshots.diff.py` it
  is at least 60% without invoking a real `btrfs` command.
- `ruff check` and `ruff format --check` pass on new and changed files.
