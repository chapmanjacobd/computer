function display.color.reset --description 'Reset color correction and unstick KWin night mode'
    # KWin can keep a stale night-mode/color-correction state after login or a
    # display switch. Inhibiting color correction while the color state is
    # reset unsticks it.
    kde-inhibit --colorCorrect sleep 0.1
    xcalib.reset
end
