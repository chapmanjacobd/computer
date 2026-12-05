function kde.plasma.restart --description 'Restart plasmashell and wait for its DBus interface'
    kquitapp6 plasmashell; or pkill -x plasmashell
    # kquitapp6 is asynchronous. Wait for the old instance to exit so the
    # readiness check below cannot be satisfied by it.
    for i in (seq 50)
        pgrep -x plasmashell >/dev/null; or break
        sleep 0.1
    end
    systemd-run --user --collect --quiet -- kstart plasmashell
    kde.wait.plasmashell 10
end
