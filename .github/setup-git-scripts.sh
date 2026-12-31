#!/usr/bin/env bash

set -Eeuo pipefail

repo="$HOME/github/xk/git-scripts"

if [ -d "$repo/.git" ]; then
    git -C "$repo" pull --ff-only
else
    mkdir -p "$(dirname "$repo")"
    git clone https://github.com/chapmanjacobd/git-scripts.git "$repo"
fi
