complete -c video.to.transparent.gif -f
complete -c video.to.transparent.gif -n '__fish_is_nth_token 1' -a '(__fish_complete_suffix .mp4 .mkv .webm .mov .avi)' -d 'Input video'
