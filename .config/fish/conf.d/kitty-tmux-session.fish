if not status is-interactive
    return
end

# Give the snapshot script a per-terminal place to ask fish for the text
# currently being typed. The script sends SIGUSR1; the handler below writes the
# commandline buffer, and the script removes the old buffer before signalling
# so it only reads the file the handler recreates.
set -q SESSION_DRAFT_DIR[1]
or begin
    set -l draft_base /tmp/kitty-tmux-session-(id -u)
    if set -q XDG_RUNTIME_DIR
        set draft_base $XDG_RUNTIME_DIR/kitty-tmux-session
    end
    set -gx SESSION_DRAFT_DIR $draft_base/drafts
end
command mkdir -p "$SESSION_DRAFT_DIR"
or return
command chmod 700 "$SESSION_DRAFT_DIR" 2>/dev/null

set -l tty_name (command tty 2>/dev/null)
if test -n "$tty_name"; and string match -q '/dev/*' -- $tty_name
    set -l tty_id (string replace -r '^/' '' -- $tty_name | string replace -a / -)
    set -gx SESSION_DRAFT_FILE $SESSION_DRAFT_DIR/draft-$tty_id
    # Register this pid so the snapshot script only signals fish that
    # installed the handler.  A child fish script inherits the environment
    # but never runs this block, so it stays unregistered and is not killed.
    set -gx SESSION_HANDLER_FILE $SESSION_DRAFT_DIR/handler-$fish_pid
    command echo $tty_name >$SESSION_HANDLER_FILE
    # The pty may have been reused; start from an empty draft.
    : >$SESSION_DRAFT_FILE
end

function __session_dump_draft --on-signal USR1
    set -q SESSION_DRAFT_FILE[1]
    or return
    set -l draft_file $SESSION_DRAFT_FILE[1]
    set -l tmp "$draft_file.tmp.$fish_pid"
    commandline -b >$tmp 2>/dev/null
    or begin
        command rm -f $tmp
        return
    end
    # `command` skips any user mv wrapper; it may not understand -f.
    command mv -f $tmp "$draft_file"
end

# A draft that was executed is no longer a draft. Truncate it so a later
# snapshot cannot restore a stale commandline if the signal is missed.
function __session_clear_draft --on-event fish_preexec
    set -q SESSION_DRAFT_FILE[1]
    or return
    : >$SESSION_DRAFT_FILE[1]
end

# Do not leave a draft behind for a pty that a later shell may reuse.
function __session_cleanup --on-event fish_exit
    set -q SESSION_DRAFT_FILE[1]
    and command rm -f "$SESSION_DRAFT_FILE[1]"
    set -q SESSION_HANDLER_FILE[1]
    and command rm -f "$SESSION_HANDLER_FILE[1]"
end

