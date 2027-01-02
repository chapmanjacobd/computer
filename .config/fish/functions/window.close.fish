# Defined interactively
function window.close
    set -l win (windows.fzf)
    if test -z "$win"
        return 0
    end

    if _is_wayland; and qdbus org.kde.KWin / >/dev/null 2>&1
        _windows.kwin close "$win"
        return $status
    end

    wmctrl -c "$win"
end
