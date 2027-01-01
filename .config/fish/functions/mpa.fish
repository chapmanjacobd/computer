# Defined via `source`
function mpa --wraps=mpv
    set -l socket
    if set -q MPA_SOCKET[1]; and test -n "$MPA_SOCKET"
        set socket "$MPA_SOCKET"
    else if set -q XDG_RUNTIME_DIR[1]; and test -n "$XDG_RUNTIME_DIR"
        set socket "$XDG_RUNTIME_DIR/mpa.socket"
    else
        set socket "$HOME/.config/mpv/mpa.socket"
    end
    mpv --input-ipc-server="$socket" -profile audio $argv
end
