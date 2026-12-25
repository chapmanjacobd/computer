function system.dpi.125
    if not _is_wayland
        xrandr --dpi 120
    end
    if test -n "$DISPLAY"
        echo 'Xft.dpi: 120' | xrdb -override
    end
    _screen.scale 1.25
    kwriteconfig6 --file kdeglobals --group KScreen --key ScaleFactor 1.25
    sed -i -E 's/^Gdk\/UnscaledDPI .*/Gdk\/UnscaledDPI 122880/' ~/.config/xsettingsd/xsettingsd.conf

    set fopt layout.css.devPixelsPerPx
    set fset 1.25

    for profile in ~/.mozilla/firefox/*/
        set -l target "$profile/user.js"
        if test -f $target; and grep -q "user_pref(\"$fopt\"," $target
            sed -i "s/user_pref(\"$fopt\",.*/user_pref(\"$fopt\",$fset);/" $target
        else
            echo "user_pref(\"$fopt\",$fset);" >>$target
        end
    end

    qdbus org.kde.plasmashell /PlasmaShell org.kde.PlasmaShell.evaluateScript 'panels().forEach(function(panel) { if (panel.location === "bottom" && panel.screen >= 0) panel.height = 42; });'

    if not _is_wayland
        kwin.restart
    end
end
