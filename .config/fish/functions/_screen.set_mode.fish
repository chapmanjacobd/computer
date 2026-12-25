function _screen.set_mode --argument-names output mode
    set -l id (_screen.mode_id $output $mode)
    if test -z "$id"
        echo "screen: mode $mode not found on $output" >&2
        return 1
    end

    kscreenctl $output set-mode $id
end
