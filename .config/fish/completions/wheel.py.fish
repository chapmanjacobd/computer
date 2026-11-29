complete -c wheel.py -l remap-sides -d 'Remap side buttons to PageUp/PageDown'
complete -c wheel.py -l drag-scroll -x -a 'none middle right both' -d 'Button held while moving the device to scroll'
complete -c wheel.py -l drag-scroll-pixels -x -d 'Device movement in pixels per scroll notch (default: 40)'
complete -c wheel.py -a '/dev/input/event*' -d 'Input device'
