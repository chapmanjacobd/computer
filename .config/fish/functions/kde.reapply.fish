function kde.reapply --description 'Reapply per-display color, input and clock state'
    display.color.reset
    input.x11.reset
    input.ibus.restart
    input.trackball.scroll
    kde.clock.isodate
end
