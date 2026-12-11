# Defined interactively
function windows.maximize.all
    if _is_wayland; and qdbus org.kde.KWin / >/dev/null 2>&1
        _windows.kwin maximize
        or return
    else
        for win in (windows | grep -iv plasma | cut -f1 -d' ')
            wmctrl -i -r $win -b toggle,maximized_horz,maximized_vert
            wmctrl -i -r $win -b add,maximized_horz,maximized_vert
        end
    end

    set is_enabled (kreadconfig6 --file kwinrc --group Plugins --key monocle_ultrawideEnabled)
    if test "$is_enabled" = true
        # screen.ultrawide.monocle.off
        sleep 0.5
        # screen.ultrawide.monocle.on
    end
end
