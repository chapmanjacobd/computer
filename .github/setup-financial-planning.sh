#!/usr/bin/env bash

set -Eeuo pipefail

repo="$HOME/github/xk/financial-planning"

if [ -d "$repo/.git" ]; then
    git -C "$repo" pull --ff-only
else
    mkdir -p "$(dirname "$repo")"
    git clone https://github.com/chapmanjacobd/financial-planning.git "$repo"
fi
