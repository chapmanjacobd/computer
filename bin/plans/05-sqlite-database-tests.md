# Plan: SQLite and database tool tests

## Goal

Add tests for the local SQLite utilities using temporary databases. No test may
download data, touch the user's real database, or require a running service.

## Scope

Add test files for:

- `sqlite.diskusage.py`
- `sqlite.fill.imdb`
- `sqlite.fix.id.autoincrement.py`

## Conventions

- Use `tmp_path` and `sqlite3` directly to build fixtures.
- Use `load_script` from the shared `conftest.py`.
- Prefer real SQLite behavior over mocks.
- Capture stdout with `capsys` where return values are not available.
- Do not commit.

## Work items

### 1. `sqlite_diskusage_tests.py`

Cover:

- `format_size` at byte/KiB/MiB/GiB boundaries.
- `format_row_count` for `None`, zero, and large counts.
- `SQLiteAnalyzer.get_column_stats`:
  - all-NULL, all-zero, all-empty-string, and mixed columns;
  - numeric columns and text columns;
  - a zero-row table;
  - a column whose comparison is incompatible, which must fall back to the
    documented null-count behavior.
- `SQLiteAnalyzer.get_database_structure`:
  - table list excludes `sqlite_*` internal tables;
  - row counts and column metadata;
  - single-column and multi-column indexes are attached to the correct parent;
  - empty database and a non-existent file raising `FileNotFoundError`;
  - table and column names that require quoting, such as `select` and names
    containing spaces.
- `get_table_warnings` for empty tables, missing primary keys, and tables with
  NULLs or duplicate-looking data, according to the current implementation.

Do not test the curses UI. If `main` is testable without a terminal, add one
non-interactive smoke test; otherwise skip it.

### 2. `sqlite_fill_imdb_tests.py`

Cover the pure and local-database layers without downloads:

- `norm`, `norm_short`, `human`, and `to_int`.
- `parse_tsv` with headers, missing columns, empty values, and `\N` markers.
- `build_index` from small local TSV files and a temp SQLite database.
- `clean_title_str`, `extract_title`, and `parse_filename` for movies,
  episodes, years, quality tags, and release groups.
- `score_title`, `find_best`, and `find_series` for exact matches, year
  mismatches, episode matches, and no match.
- `is_empty` for `None`, empty strings, whitespace, and real values.
- `enrich` with a temp database and a fixture index. Monkeypatch `download`
  and `get_files` so no network call is possible; assert `--dry-run` leaves
  rows unchanged and a real run fills only empty fields.

Include a regression case where two titles differ only by punctuation or a
year suffix.

### 3. `sqlite_fix_id_autoincrement_tests.py`

Cover:

- a table with a non-autoincrement integer `id` and no NULLs;
- NULL ids filled from `MAX(id) + 1` in row order;
- a custom `--id-column` name;
- a table that does not exist returns `False` and prints an error;
- a missing ID column returns `False`;
- an empty table;
- a table with other columns and defaults preserved after the table is
  recreated;
- idempotence: running twice succeeds and keeps the same rows;
- a failure partway through does not leave a `*_temp` table behind. If the
  current code has this bug, write the failing test first and fix it with a
  transaction or explicit cleanup.

Use `sqlite3` row comparisons to assert the full table contents, not just the
row count.

## Acceptance criteria

- Each suite passes with `uv run pytest -q <file>`.
- No test reads or writes a database outside `tmp_path`.
- No test performs network access; the IMDb download functions are
  monkeypatched in every `enrich` test.
- Statement coverage for `sqlite.diskusage.py` and
  `sqlite.fix.id.autoincrement.py` is at least 80%; `sqlite.fill.imdb` coverage
  focuses on title parsing, indexing, matching, and `enrich` rather than the
  download helpers.
- `ruff check` and `ruff format --check` pass on new and changed files.
