# Plan: `wine.game` coverage

## Goal

Raise `wine.game` from roughly 21% statement coverage to at least 60%, with the
first priority on functions that delete files, modify launcher state, or build
environments. Extend the existing `wine.game.test.py`; do not replace it.

## Scope

Only `wine.game` and `wine.game.test.py`. Do not touch `wine.game.add` in this
plan; it already has separate tests.

## Conventions

- Use `tmp_path` and fake `HOME`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`,
  `XDG_CACHE_HOME`, and `XDG_DESKTOP_DIR` values.
- Never read the real user's Heroic, Lutris, Steam, Wine, or game directories.
- Monkeypatch `shutil.which`, `subprocess.run`, `Path("/proc").iterdir`, and
  launcher-running checks as needed.
- Use the existing `make_launch` helper and `wg` module loader.
- Do not commit.

## Work items

### 1. Pure path and environment helpers

Cover:

- `env_set` and `env_get` for new, existing, and defaulted values.
- `set_proton_game_id` for Steam, GOG, Epic, and unknown stores.
- `expand` for `$HOME`, `${HOME}`, unknown variables, and no variables.
- `under`, `same_path`, and `paths_overlap` for equal paths, parents,
  siblings, prefix lookalikes, and symlinks.
- `normalize_exe` and `normalized_abs` for relative paths, Windows separators,
  drive-relative paths, `..`, and `None`.

Use table-driven tests with `tmp_path` paths.

### 2. Runner and launcher discovery

Cover:

- `system_wine`, `steam_install_path`, `proton_data_path`, `wine_prefix_path`,
  `proton_template_dir`, and `usable_runner` with fake files and
  monkeypatched `shutil.which`.
- `repair_proton_template` when the template is missing, complete, and
  partially present.
- `lutris_runner_root`, `lutris_proton_dir`, `runner_bin_from_version`, and
  `lutris_umu_id`.
- `heroic_settings`, `heroic_app_name`, `heroic_records`, `heroic_entries`, and
  `heroic_install_info` from small JSON/YAML fixtures.
- `heroic_candidates` for:
  - a Proton game with a prefix;
  - a Proton game without a prefix falling back to system Wine;
  - a Wine game with a per-game runner;
  - a missing per-game runner falling back to the global runner;
  - a game with wrappers, launch parameters, and environment options;
  - DLC/stub entries without an executable and without per-game config;
  - a missing install directory.

Assert the resulting `Launch` fields and notes.

### 3. Safe removal

This is the highest-priority group.

- `protected_path`: `/`, `$HOME`, paths containing `$HOME`, mount points
  (monkeypatch `os.path.ismount`), system roots, launcher data/config, and
  common home subdirectories.
- `removable_install_dir`:
  - a normal game directory is removable;
  - a symlink, missing directory, default install root, protected path, and a
    directory shared with another launch are not;
  - a directory containing another game's install is not.
- `prefix_removed_with_install` for equal, parent, child, and unrelated paths.
- `removable_prefix`:
  - a game-specific prefix with `drive_c` or `pfx` is removable;
  - a shared prefix, a prefix containing another install, a launcher default
    prefix, a non-prefix directory, and an empty directory are not.
- `remove_files` for existing, missing, and unreadable paths.
- `remove_heroic_game` and `remove_lutris_game` with fake launches:
  - `--dry-run` changes nothing;
  - `--yes` removes only the expected settings, shortcuts, install, and
    prefix;
  - `--keep-prefix` and `--keep-settings` preserve the matching paths;
  - a shared install or prefix is preserved;
  - missing files are reported but do not abort the remaining removals.

Use `capsys` for summaries and assert the exact set of remaining paths after
each operation.

### 4. Shortcuts, caches, and confirmation

Cover:

- `xdg_desktop_dir` from `XDG_DESKTOP_DIR`, from `user-dirs.dirs`, and fallback
  to `$HOME/Desktop`.
- `lutris_shortcut_paths` for a launch with and without an ID/slug.
- `lutris_path_cache_path`, `lutris_path_cache_has`, and
  `remove_lutris_path_cache` with absent, malformed, and valid JSON.
- `print_paths`, `print_removal_summary`, and `confirm_removal` with scripted
  `input` responses.
- `launcher_running` with a monkeypatched `/proc` iterator.

### 5. CLI behaviour

Add tests for `main` that do not launch a game:

- `--list` with no games and with fixture games;
- no selector exits non-zero;
- an ambiguous selector exits non-zero;
- `--rm --dry-run` prints what would be removed and changes nothing;
- `--rm --yes` removes a fake game in a fake home;
- `--keep-prefix` and `--keep-settings` combinations;
- `--run` argument splitting already covered by the existing tests remains
  green.

## Acceptance criteria

- `uv run pytest -q wine.game.test.py` passes.
- `wine.game` statement coverage is at least 60%, measured with:
  `uv run coverage run --include='wine.game' -m pytest wine.game.test.py`
  followed by `uv run coverage report -m --include='wine.game'`.
- Every deletion test asserts exact remaining paths.
- No test reads or writes outside `tmp_path`.
- `ruff check` and `ruff format --check` pass on new and changed files.
