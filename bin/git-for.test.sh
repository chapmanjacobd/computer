#!/bin/sh -eu
# 0BSD (BSD Zero Clause)
# shellcheck enable=

cd "$(dirname "$0")"
PATH=$PWD:$PATH
export PATH

root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT

fail () {
    echo "FAIL: $*" >&2
    exit 1
}

check () {
    want=$1
    shift
    got=$("$@") || fail "'$*' failed"
    if [ "$got" != "$want" ]; then
        printf 'FAIL: %s\ngot:\n%s\nwant:\n%s\n' "$*" "$got" "$want" >&2
        exit 1
    fi
}

git init -q "$root"
git init -q "$root/alpha"
git init -q "$root/beta"
mkdir "$root/plain"
mkdir "$root/not-repo"
rm -rf "$root/not-repo/.git"
git -C "$root/alpha" -c user.name=test -c user.email=test@example.com commit -q --allow-empty -m init
git -C "$root" worktree add -q "$root/worktree" -b linked

# Only direct child repositories run; the root repository and plain children
# are skipped.
check 'alpha
beta
worktree' git for "$root" sh -c 'basename "$PWD"'

# Every repository is visited even after one command fails, and the failure is
# reported.
git init -q "$root/bad"
got=$(git for "$root" sh -c 'test "$(basename "$PWD")" != bad' 2>/dev/null || echo "status:$?")
printf '%s\n' "$got" | grep -q '^status:1$' || fail "expected exit 1, got: $got"
got=$(git for "$root" sh -c 'basename "$PWD"' 2>&1 >/dev/null)
printf '%s\n' "$got" | grep -q '==> bad' || fail "failed repository was not visited: $got"
printf '%s\n' "$got" | grep -q '==> worktree' || fail "visit stopped after failure: $got"

# Missing arguments, non-directories, and empty directories are errors.
status=0
git for >/dev/null 2>&1 || status=$?
[ "$status" -eq 2 ] || fail "missing arguments exited $status, want 2"
status=0
git for "$root/plain" true >/dev/null 2>&1 || status=$?
[ "$status" -eq 1 ] || fail "no child repositories exited $status, want 1"
status=0
git for "$root/alpha/README" true >/dev/null 2>&1 || status=$?
[ "$status" -eq 2 ] || fail "non-directory exited $status, want 2"

echo PASS
