function input.ibus.restart --description 'Restart ibus if it is running'
    command -q ibus; or return 0
    # KDE can start ibus a few seconds into login. Wait briefly so the restart
    # targets that daemon instead of racing it.
    for i in (seq 30)
        pgrep -x ibus-daemon >/dev/null; and break
        sleep 0.1
    end
    pgrep -x ibus-daemon >/dev/null; or return 0
    ibus restart
end
