if set -q XDG_RUNTIME_DIR; and test -d "$XDG_RUNTIME_DIR"
    set --global --export TMUX_TMPDIR "$XDG_RUNTIME_DIR"
end
