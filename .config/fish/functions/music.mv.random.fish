function music.mv.random
    lb database copy play-counts ~/lb/audio.db /home/xk/lb/fs/audio.db --source-prefix ~/sync/audio/weekly/mnt/ --target-prefix /mnt/

    for dir in ~/sync/audio/weekly/mnt/d*/check/audio
        if test -d "$dir"
            lb mv "$dir/" (d check/audio/)
        end
    end
    folders.empty.delete ~/sync/audio/weekly

    lb relmv (
        lb play media --db ~/lb/fs/audio.db --local -E /sync/ -E /net/ -w 'play_count=0' -u random --fetch-siblings if-audiobook -L 1600 -p f --exists | string match -r '^/mnt/d[0-9]+/check/audio/.*'
    ) ~/sync/audio/weekly/

    lb relmv (
        lb play media --db ~/lb/fs/audio.db --local -E /sync/ -E /net/ -w 'play_count=0' -FC=+4 -FC=-16 -p bf --folders --exists | string match -r '^/mnt/d[0-9]+/check/audio/.*' | shuf | head -n 30
    ) ~/sync/audio/weekly/

    lb file normalize --run ~/sync/audio/
    files.casefold ~/sync/audio/ --run
end
