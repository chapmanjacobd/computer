# Defined via `source`
function mpi --wraps=mpv
    set -l socket
    if set -q MPI_SOCKET[1]; and test -n "$MPI_SOCKET"
        set socket "$MPI_SOCKET"
    else if set -q XDG_RUNTIME_DIR[1]; and test -n "$XDG_RUNTIME_DIR"
        set socket "$XDG_RUNTIME_DIR/mpi.socket"
    else
        set socket "$HOME/.config/mpv/mpi.socket"
    end
    mpv --input-ipc-server="$socket" -profile image $argv
end
