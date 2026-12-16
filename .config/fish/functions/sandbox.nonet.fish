function sandbox.nonet --description 'Run a command offline with read-only CWD and a temporary home'
    # --new-session drops the controlling terminal; skip it when attached to a TTY
    # so interactive shells keep job control.
    set -l sandbox_session_args --new-session
    if test -t 0; or test -t 1; or test -t 2
        set sandbox_session_args
    end
    command bwrap \
        --unshare-all $sandbox_session_args --die-with-parent \
        --cap-drop ALL --clearenv \
        --ro-bind /usr /usr \
        --ro-bind /bin /bin \
        --ro-bind /lib /lib \
        --ro-bind-try /lib64 /lib64 \
        --ro-bind-try /etc/ld.so.cache /etc/ld.so.cache \
        --proc /proc --dev /dev --tmpfs /tmp \
        --dir /home/sandbox \
        --setenv HOME /home/sandbox \
        --setenv PATH /usr/bin:/bin \
        --ro-bind "$PWD" /work \
        --chdir /work \
        -- $argv
end
