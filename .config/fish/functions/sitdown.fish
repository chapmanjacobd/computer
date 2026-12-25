# Defined interactively
function sitdown
    pkill projectM-jack
    pkill -9 projectM-pulsea

    # The ultrawide can be plugged into any DisplayPort port (DP-1, DP-2, ...),
    # and enumerates as DisplayPort-N or DP-N depending on the session.
    _screen.only 'DisplayPort-[0-9]+|DP-[0-9]+' 3440x1440@160 '' 1.25
    or return 1
    screen blank 300
    # screen.ultrawide.monocle.on

    pactl set-default-sink alsa_output.usb-Apple__Inc._USB-C_to_3.5mm_Headphone_Jack_Adapter_DWH152405TPJKLTA5-00.analog-stereo
    vol 60

    sudo pkill -f wheel.py
    kde.reapply &

    system.dpi.125
end
