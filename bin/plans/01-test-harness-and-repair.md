# Plan: Test harness and repair stale suites

## Goal

Make `uv run pytest` discover and run every Python test in this directory, and
repair the tests that currently fail or cannot be collected. Do this before
adding new coverage so later plans start from a green baseline.

## Scope

- Create `pytest.ini` and `conftest.py`.
- Repair `savings_tests.py`, `condos_tests.py`, and `git_absorb_tests.py`.
- Delete `timecalc_tests.py` and `folders.merge.test.py` (stale/orphaned).
- Small production refactor in `savings.py` is allowed only to expose stable
  defaults for tests.

Do not add new feature tests here; later plans cover that.

## Conventions

- Work from `/home/xk/bin`.
- Python tests use `pytest`, table-driven cases where practical, and
  `hypothesis` for invariants when it reduces repetition.
- Load extensionless or dotted scripts through a helper; do not rename scripts.
- Run commands with `uv run`.
- Do not commit; the plan runner handles commits.

## Work items

### 1. Add pytest discovery configuration

Create `pytest.ini`:

```ini
[pytest]
python_files = *_tests.py *_test.py *.test.py test_*.py
pythonpath = .
addopts = -ra --import-mode=importlib
testpaths = .
norecursedirs = .git __pycache__ .pytest_cache .ruff_cache .hypothesis
```

Verify `uv run pytest --collect-only -q` collects the suite without import
errors.

### 2. Add a shared script loader

Create `conftest.py` with a `load_script` fixture that:

- resolves a filename relative to the `conftest.py` directory;
- derives a safe module name when one is not supplied;
- uses `importlib.machinery.SourceFileLoader` and
  `importlib.util.spec_from_loader`;
- inserts the module into `sys.modules` before executing it;
- returns the module.

Keep the fixture small. Later plans may extend `conftest.py` with git or
filesystem fixtures.

### 3. Repair `savings_tests.py`

Root cause: the tests load the live `savings.toml` and then index
`args["owner"]`. The code now defaults to a single `"primary"` owner when the
TOML has no `[owner]` table, so 39 of 44 tests fail with `KeyError: 'owner'`.

- Add `default_config()` to `savings.py`. Move the existing defaults dictionary
  out of `load_toml_config` into this function and return a deep copy.
  `load_toml_config` should call it and merge the TOML data over it.
- In `savings_tests.py`, build `make_args` from `savings.default_config()` so
  the tests do not depend on the user's live TOML.
- Normalize owners explicitly: use `savings._owners(args)` and create
  `args.setdefault("owner", {})` entries as needed before assigning balances.
  Do not index `args["owner"]` directly.
- Preserve the existing test overrides and balance-key handling.
- Add one multi-owner allocation case if the suite does not already cover it.

Run:

```sh
uv run pytest -q savings_tests.py
```

All 44 tests must pass.

### 4. Repair `condos_tests.py`

The test imports `condo`; the script is `condos.py`. Change the import to
`condos` and update any module references. Run:

```sh
uv run pytest -q condos_tests.py
```

All collected tests must pass.

### 5. Remove orphaned `timecalc_tests.py`

No `chronocalc` module or command exists anywhere in the repository. Delete
`timecalc_tests.py` rather than leaving a collection error. Mention the path in
the summary so it can be recovered from git history if the command returns.

### 6. Remove stale `folders.merge.test.py`

This file imports `read_relative_file_tree_dict` from a different installed
`tests` package and tests the `library` wrapper, not local code. Delete it.
Plan 03 adds tests for the local folder-merge logic.

### 7. Make `git_absorb_tests.py` degrade to a visible skip

When `hypothesis` is unavailable, collection currently aborts the whole run.
Replace the direct imports with:

```python
hypothesis = pytest.importorskip("hypothesis")
given = hypothesis.given
settings = hypothesis.settings
st = pytest.importorskip("hypothesis.strategies")
```

Keep the tests unchanged otherwise. Install `hypothesis` in the dev environment
if needed, then run:

```sh
uv run --with pytest --with hypothesis pytest -q git_absorb_tests.py
```

The tests must pass when the dependency is present and show as skipped, not
error, when it is absent.

### 8. Verify the full suite

Run:

```sh
uv run pytest -q
```

Requirements:

- no collection errors;
- no references to missing modules;
- all runnable tests pass, with only explicit optional-dependency skips;
- `ruff check` and `ruff format --check` pass on changed Python files.

## Acceptance criteria

- One `uv run pytest` command discovers the Python tests.
- `savings_tests.py` and `condos_tests.py` are green.
- `git_absorb_tests.py` passes with `hypothesis`, or skips visibly without it.
- The two orphaned test files are gone.
- No production behavior changes beyond the `default_config()` extraction.
