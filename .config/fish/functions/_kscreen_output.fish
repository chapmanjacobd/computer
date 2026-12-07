function _kscreen_output --argument-names pattern mode
    set -l matches (_kscreen_outputs | string match -r "^($pattern)\$")
    if test -z "$mode"
        echo $matches[1]
        return
    end

    # Connectors can share a naming pattern (DP-1, DP-2, ...), so pick the one
    # that actually supports the requested resolution. Modes may not be
    # populated yet right after a hotplug; fall back to the first match and let
    # the caller retry.
    set -l resolution (string replace -r '@.*' '' -- $mode)
    for output in $matches
        if kscreenctl $output list-modes 2>/dev/null | string match -q -- "*:$resolution@*"
            echo $output
            return 0
        end
    end

    echo $matches[1]
end
