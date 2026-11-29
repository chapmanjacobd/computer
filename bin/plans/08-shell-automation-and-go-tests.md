# Plan: Shell automation and Go tests

## Goal

Cover the remaining first-party automation script and strengthen the Go tool
tests. The fish git wrappers are covered by plan 04; this plan focuses on
`run.plans` and `centroidify`.

## Scope

- `run.plans`
- `centroidify/main.go` and `centroidify/main_test.go`

Do not test third-party vendored scripts or hardware-specific wrappers here.

## Conventions

- Use pytest wrappers with `tmp_path` and `subprocess.run`, skipping cleanly
  when `bash`, `git`, or `go` is unavailable.
- Set deterministic git identity and dates for any temporary repository.
- Go tests are table-driven and use `t.Errorf` for assertions, not
  `t.Fatalf`, except for setup failures.
- Do not commit.

## Work items

### 1. `run_plans_tests.py`

Create a temp git repository with a `plans/` directory and a fake agent script.
The fake agent reads the prompt, modifies a file in the repo, and exits with a
configurable status.

Cover:

- no plans directory: `run.plans` exits non-zero with a useful message;
- empty plans directory: exits 0 and prints the no-plans message;
- one plan and a successful agent: exactly one commit is created, the commit
  message is the plan filename, and the plan file plus the agent's changes are
  committed;
- two plans: two commits, processed in filename order;
- staged index before start: refuses to run and changes nothing;
- dirty tracked or untracked files outside `plans/`: refuses to run;
- agent failure without changes: stops by default, no commit;
- agent failure without changes with `--keep-going`: continues to the next
  plan;
- agent failure after leaving changes: stops even with `--keep-going`, leaving
  the changes visible;
- a plan that produces no changes: prints the no-changes message and creates
  no commit;
- an absolute `plans` path outside the repository: refuses to run.

Assert the full `git log --format=%s` list, working-tree status, and exit codes.
Use `bash run.plans -- <fake-agent>`; the fake agent must be executable.

### 2. `centroidify` Go tests

Extend `main_test.go` with table-driven tests for:

- `formatCoord`: integer, five decimals, trailing zeros, negative values, and
  rounding at the fifth decimal.
- `isNullJSON`: empty, `null`, whitespace, object, and array values.
- `safeGeom` and `safeBool`: normal return, nil result, and recovered panic.
- `representativePoint`:
  - Point returns the same geometry and `isPoint=true`;
  - LineString midpoint;
  - MultiLineString chooses the longest component;
  - empty MultiLineString falls back or errors according to the current
    contract;
  - Polygon centroid inside;
  - U-shaped polygon centroid outside falls back to a point on the surface;
  - GeometryCollection fallback.
- `midpointOfLongestLine` for a single line, multiple lines, and zero lines.
- `worker`: feed a channel with valid GeoJSON, null geometry, malformed JSON,
  and invalid geometry; close the channel; assert the `Result` flags and output
  bytes for each case. Do not call `main`.

Run:

```sh
cd centroidify
gofmt -l .
go test ./...
```

There must be no formatting diffs and no failing tests.

## Acceptance criteria

- `uv run pytest -q run_plans_tests.py` passes, or skips visibly when `bash`
  is unavailable.
- `go test ./...` in `centroidify` passes.
- `run.plans` tests assert commits and working-tree state, not just stdout.
- `centroidify` tests cover the error and fallback paths listed above.
- No test touches a real home directory or remote.
