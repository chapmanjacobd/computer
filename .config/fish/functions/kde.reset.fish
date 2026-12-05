function kde.reset --description 'Restart the KDE session and reapply its state'
    set -lx DISPLAY ':0'
    ps.pause ffmpeg

    kde.restart
    kde.reapply

    windows.maximize.all
    ps.resume.all
end
