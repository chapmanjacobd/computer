function kwin.restart --description 'Restart KWin on X11, reconfigure it on Wayland'
    if not _is_wayland
        systemd-run --user --collect --quiet -- kwin_x11 --replace
    else
        qdbus org.kde.KWin /KWin reconfigure
    end
end
