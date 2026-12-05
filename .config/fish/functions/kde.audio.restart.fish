function kde.audio.restart --description 'Restart PipeWire and WirePlumber'
    systemctl --user restart pipewire-pulse.socket pipewire-pulse.service pipewire.service wireplumber.service
end
