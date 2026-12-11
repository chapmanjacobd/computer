# Defined interactively
function standup.horizontal
    _screen.only 'DVI-D-[0-9]+' 1920x1080@60
    or return 1

    # screen.ultrawide.monocle.off
    #bash -c 'kquitapp6 plasmashell || killall plasmashell; systemd-run --user kstart plasmashell'
    screen blank
    not _is_wayland; and xset +dpms
    #breaktimer disable
    kde.reapply &
end
