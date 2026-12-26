function video.mv.random
    lb database copy play-counts ~/lb/video.db /home/xk/lb/fs/video.db --source-prefix ~/sync/video/keep/mnt/ --target-prefix /mnt/

    lb mv ~/sync/video/keep/ (d library/video/)
    mkdir -p ~/sync/video/keep/

    lb relmv (
        lb play video --db ~/lb/fs/video.db -E /sync/ -E /net/ --local -pf --exists -L 2 | string match -r '^/mnt/d[0-9]+/check/.*'
    ) ~/sync/video/other/

    lb relmv (
        lb play video --db ~/lb/fs/video.db -E /sync/ -E /net/ --local --upper 6 -pf --exists -L 5 | string match -r '^/mnt/d[0-9]+/check/.*'
    ) ~/sync/video/other/

    lb mv -eMKA -eMP3 -eOPUS -E='*/keep/*' -E='*/other/*' ~/sync/video/ ~/sync/audio/

    lb db add fs --video ~/lb/video.db ~/sync/video/other/
end
