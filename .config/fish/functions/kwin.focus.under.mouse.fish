# Defined via `source`
function kwin.focus.under.mouse
    kwriteconfig6 --file kwinrc --group Windows --key FocusPolicy FocusUnderMouse
    qdbus org.kde.KWin /KWin reconfigure
end
