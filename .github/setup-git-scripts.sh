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

# Remove links created by older versions of this script. Commands are now
# discovered directly from the checkout through PATH.
for link in "$install_dir"/git-* "$install_dir"/gitconfig.format; do
    [ -L "$link" ] || continue
    target="$(readlink "$link")"
    case "$target" in
        "$repo"/git-*|"$repo"/gitconfig.format) unlink "$link" ;;
    esac
done
