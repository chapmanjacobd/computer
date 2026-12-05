function kde.restart --description 'Restart Plasma, KWin and the audio stack'
    kde.plasma.restart
    kwin.restart
    kde.audio.restart
end
