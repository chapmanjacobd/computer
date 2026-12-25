function _screen.scale --argument-names scale
    # kscreenctl expects a percentage ("125%"), not a scale factor ("1.25").
    set -l value $scale
    set -l percent
    if string match -q '*%' -- $value
        set percent (string replace -r '%$' '' -- $value)
    else
        set percent (math "round($scale * 100)")
        set value $percent%
    end

    for output in (_kscreen_outputs)
        set -l current (kscreenctl $output --json 2>/dev/null | jq -r '.scale // empty')
        if test -n "$current"
            set -l current_percent (math "round($current * 100)")
            test "$current_percent" = "$percent"; and continue
        end
        kscreenctl $output set-scale $value
        or return 1
    end
end
