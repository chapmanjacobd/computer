# Defined interactively
function cd.audio.dump
    cd (nofs which d:/check/internals/audio/)
    whipper cd cd.audio.dump --offset=+6
    echo 'remember to copy to library'
    echo cp -r ./ (d dump/audio/music/)
end
