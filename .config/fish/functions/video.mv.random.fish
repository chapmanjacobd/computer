function video.mv.random
    lb database copy play-counts ~/lb/video.db /home/xk/lb/fs/video.db --source-prefix ~/sync/video/keep/mnt/ --target-prefix /mnt/

    lb mv ~/sync/video/keep/ (d library/video/)
    mkdir ~/sync/video/keep/

    lb relmv (
        lb play video --db ~/lb/fs/video.db -E /sync/video/other/ --local -pf --exists -L 2
    ) ~/sync/video/other/

    lb relmv (
        lb play video --db ~/lb/fs/video.db -E /sync/video/other/ --local --upper 6 -pf --exists -L 5
    ) ~/sync/video/other/

    lb mv -eMKA -eMP3 -eOPUS ~/sync/video/ ~/sync/audio/

    lb db add fs --video ~/lb/video.db ~/sync/video/other/
end
