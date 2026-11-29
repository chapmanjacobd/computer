# Plan: Existing suite coverage

## Goal

Extend the command test suites that already exist but leave substantial logic
untested. Work one suite at a time and keep each suite green before moving to
the next.

## Scope

- `fanctl_tests.py`
- `perf_tune_tests.py`
- `directdownload_best_tests.py`
- `wheel_tests.py`
- `harvest_tests.py`
- `torrent_best_tests.py`

Do not create new production features. If a test exposes a bug, fix it
minimally and keep the regression test.

## Conventions

- Reuse the existing fixtures, `SimpleNamespace` builders, and HTML fixtures.
- Prefer fixture files and monkeypatched subprocesses over real hardware,
  `/proc`, `/sys`, or network access.
- Use table-driven tests for branch-heavy parsing.
- Do not commit.

## Work items

### 1. `fanctl`

Current coverage: about 33%.

Add tests for:

- `service_unit` text, including the executable path quoting.
- `build_parser` for every subcommand and default values.
- `ensure_root` when already root and when not root.
- `apply_entry` and `channel_from_entry` round-trips.
- `restore_snapshot` with a fake snapshot file, missing channels, and a
  monkeypatched timeout.
- `install_boot` and `remove_boot` with `run_systemctl` monkeypatched to
  record calls.
- `format_status` and `duty_bar` for auto/manual modes, missing temperatures,
  and narrow widths.
- `main` in read-only mode (non-root) for list, status, and parse errors.

Do not attempt to drive curses. Target at least 60% statement coverage.

### 2. `perf.tune`

Current coverage: about 60%.

Add tests for:

- Remaining parsers: `parse_diskstats`, `parse_netdev`, `parse_interrupts`,
  `percentile`, and `bracket_value` edge cases.
- Collectors with fixture files and monkeypatched roots:
  `collect_cpuidle`, `collect_governors`, `collect_epps`,
  `collect_block_devices`, and `collect_processes`.
- `evaluate_storage`, `evaluate_cpu`, `evaluate_general`, and
  `evaluate_kernel_log` branches not covered by the current evaluators.
- Output builders: `build_udev_rules`, `build_modprobe_conf`,
  `build_service_unit`, `permanent_files`, and `plan_permanent`.
- `format_report`, `format_apply_results`, `format_permanent_plan`, and
  `format_rpm_conflicts` with fixed snapshots.
- `parse_args` for profile selection, `--json`, `--apply`, and invalid values.

Keep the existing `snapshot` fixture style. Target at least 75% statement
coverage.

### 3. `directdownload.best.py`

Current coverage: about 54%.

Add tests for:

- Breadth-first/index traversal: nested index pages, maximum depth, duplicate
  links, and links that look like files but are not.
- Link classification and title matching for whole-token matches, punctuation,
  and release names.
- Blocked-page detection and `HTTPTooManyRequestsError` handling.
- Download directory naming and filename selection when the URL and page title
  disagree.
- Stopping conditions: 403/429, no remaining candidates, and repeated pages.
- `pace_links` with a monkeypatched clock.

Use `BeautifulSoup` fixtures in the existing style; do not fetch pages. Target
at least 70% statement coverage.

### 4. `wheel.py`

Current coverage: about 58%.

Add tests for:

- Key mapping for modifiers, scroll, horizontal wheel, and high-resolution
  events.
- Controller selection for the available backends, including the fallback when
  a backend is unavailable.
- Configuration parsing and validation.
- Event dispatch and state transitions with a fake controller.
- Error handling when the input device disappears or cannot be opened.

Stub hardware backends; do not require `/dev/input`. Target at least 75%
statement coverage.

### 5. `harvest.py`

Current coverage: about 62%.

Add tests for:

- CSV parsing for Schwab-style rows: quoted commas, missing optional columns,
  negative values, and duplicate rows.
- Total/aggregation calculations and currency formatting.
- Output formatting and warnings with `capsys`.
- `main` with temp CSV files, an empty file, and a malformed header.
- Date and holding-period boundaries.

Target at least 75% statement coverage.

### 6. `torrent.best.py`

Current coverage: about 73%.

Add tests for:

- Remaining site layouts and table variants not already in
  `torrent.best.fixtures/`.
- Candidate ranking when seeders, subtitles, resolution, and freeleech tie.
- Direct torrent URL shapes and reverse-download fallbacks.
- Stop/retry logic for 403/429 and blocked pages.
- `save_remaining_torrents` deduplication and append behavior.
- Summary printing and skip reporting.

Reuse the existing fixture HTML where possible; add a fixture only for a
distinct layout. Target at least 80% statement coverage.

## Acceptance criteria

- Every suite passes with `uv run pytest -q <file>`.
- No test uses a real network, audio device, fan, GPU, or `/proc`/`/sys` value
  that can change between runs.
- Coverage targets above are met, or the summary explains which listed cases
  were impossible without hardware and why.
- `ruff check` and `ruff format --check` pass on changed files.
