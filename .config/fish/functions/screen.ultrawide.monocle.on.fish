# Defined interactively
function screen.ultrawide.monocle.on
    kwriteconfig6 --file kwinrc --group Plugins --key monocle_ultrawideEnabled true
    qdbus org.kde.KWin /KWin reconfigure
end
