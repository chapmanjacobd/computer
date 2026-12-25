function _screen.only --argument-names pattern mode rotation scale
    set -l attempts 15
    set -q SCREEN_ATTEMPTS; and set attempts $SCREEN_ATTEMPTS

    # After a long idle period or a resume, KWin can still be reconnecting the
    # output when this runs. Applying changes to a half-initialized output
    # silently loses them, so retry until the final state is what we asked for.
    # Apply the whole layout (enable, mode, rotation, scale, disable others) in
    # one kscreen-doctor call so Plasma only has to rebuild the desktop once.
    set -l seen 0
    for attempt in (seq $attempts)
        set -l target (_kscreen_output $pattern $mode)
        if test -z "$target"
            test $attempt -lt $attempts; and sleep 1
            continue
        end
        set seen 1

        set -l changes output.$target.enable
        if test -n "$mode"
            set -l mode_id (_screen.mode_id $target $mode)
            if test -z "$mode_id"
                test $attempt -lt $attempts; and sleep 1
                continue
            end
            set -a changes output.$target.mode.$mode_id
        end

        if test -n "$rotation"
            set -l rotation_name $rotation
            switch $rotation
                case 0 none normal
                    set rotation_name none
                case 90
                    set rotation_name left
                case 180
                    set rotation_name inverted
                case 270
                    set rotation_name right
            end
            set -a changes output.$target.rotation.$rotation_name
        end

        set -l outputs (_kscreen_outputs)
        if test -n "$scale"
            for output in $outputs
                set -a changes output.$output.scale.$scale
            end
        end

        for output in $outputs
            test "$output" = "$target"; and continue
            set -a changes output.$output.disable
        end

        kscreen-doctor $changes >/dev/null
        or return 1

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
