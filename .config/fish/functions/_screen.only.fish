function _screen.only --argument-names pattern mode rotation scale
    set -l attempts 15
    set -q SCREEN_ATTEMPTS; and set attempts $SCREEN_ATTEMPTS

    set -l scale_percent
    if test -n "$scale"
        if string match -q '*%' -- $scale
            set scale_percent (string replace -r '%$' '' -- $scale)
        else
            set scale_percent (math "round($scale * 100)")
        end
    end

    # After a long idle period or a resume, KWin can still be reconnecting the
    # output when this runs. Applying changes to a half-initialized output
    # silently loses them, so retry until the final state is what we asked for.
    # Only apply changes that differ, and enable the target before disabling
    # the old output so KWin never briefly has zero outputs.
    set -l seen 0
    for attempt in (seq $attempts)
        set -l target (_kscreen_output $pattern $mode)
        if test -z "$target"
            test $attempt -lt $attempts; and sleep 1
            continue
        end
        set seen 1

        set -l fields (kscreenctl $target --json 2>/dev/null |
            jq -r '[.enabled, (.mode.id // ""), (.scale // 0)] | @tsv' 2>/dev/null |
            string split \t)
        if test (count $fields) -lt 3
            test $attempt -lt $attempts; and sleep 1
            continue
        end
        set -l enabled $fields[1]
        set -l current_mode $fields[2]
        set -l current_scale (math "round($fields[3] * 100)")

        set -l desired_mode
        if test -n "$mode"
            set desired_mode (_screen.mode_id $target $mode)
            if test -z "$desired_mode"
                test $attempt -lt $attempts; and sleep 1
                continue
            end
        end

        # Prep a disabled output before enabling it so it appears in one visual
        # change; an already-enabled target just gets the differences applied.
        if test -n "$desired_mode"; and test "$current_mode" != "$desired_mode"
            kscreenctl $target set-mode $desired_mode
            or return 1
        end
        if test -n "$scale_percent"; and test "$current_scale" != "$scale_percent"
            kscreenctl $target set-scale $scale_percent%
            or return 1
        end
        if test -n "$rotation"
            kscreenctl $target set-rotation $rotation
            or return 1
        end
        if test "$enabled" != true
            kscreenctl $target set-enabled true
            or return 1
        end

        for output in (kscreenctl list-outputs --enabled --names)
            test "$output" = "$target"; and continue
            kscreenctl $output set-enabled false
            or return 1
        end

        # A dimming factor is per-output runtime state in KWin and survives
        # output disable/enable, so clear it whenever an output is switched to.
        if _is_wayland
            kscreenctl $target set-dimming 100% 2>/dev/null
        end

        if _screen.only_verify $target $mode $scale
            return 0
        end

        test $attempt -lt $attempts; and sleep 1
    end

    if test $seen -eq 0
        echo "screen: no output found matching: $pattern" >&2
    else
        echo "screen: could not apply $mode on output matching: $pattern" >&2
    end
    return 1
end
