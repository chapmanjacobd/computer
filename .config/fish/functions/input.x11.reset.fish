function input.x11.reset --description 'Reapply X11 keyboard and pointer quirks'
    _is_wayland; and return 0
    # Keycodes and device/property IDs are specific to this machine's X server.
    xset -r 108
    xset -r 135
    xinput set-prop 9 310 1
    xmodmap -e 'clear Lock' >/dev/null
    sudo setkeycodes 6e 97 # remap Copilot key to RCtrl
end
