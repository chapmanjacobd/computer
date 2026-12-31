#!/usr/bin/env bash

set -Eeuo pipefail

repo="$HOME/github/xk/git-scripts"
install_dir="$HOME/.local/bin"

if [ -d "$repo/.git" ]; then
    git -C "$repo" pull --ff-only
else
    mkdir -p "$(dirname "$repo")"
    git clone https://github.com/chapmanjacobd/git-scripts.git "$repo"
fi

mkdir -p "$install_dir"
for script in "$repo"/git-* "$repo"/gitconfig.format; do
    [ -f "$script" ] && [ -x "$script" ] || continue
    name="$(basename "$script")"
    case "$name" in
        *.test.sh|git-x-test.sh|*_tests.py) continue ;;
    esac
    ln -sfn "$script" "$install_dir/$name"
done
