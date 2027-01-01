function _mpv.socket
    if set -q MPV_SOCKET[1]; and test -n "$MPV_SOCKET"
        echo "$MPV_SOCKET"
    else if set -q XDG_RUNTIME_DIR[1]; and test -n "$XDG_RUNTIME_DIR"
        echo "$XDG_RUNTIME_DIR/mpv.socket"
    else
        echo "$HOME/.config/mpv/socket"
    end
end
