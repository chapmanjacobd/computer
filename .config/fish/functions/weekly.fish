function weekly
    sudo journalctl --vacuum-time=10d
    sudo find /var/lib/systemd/coredump -type f -mtime +10 -delete

    trash ~/sync/.stversions/*

    music.mv.random
    #mrvideo
    porn.mv.random
    #mrrelax
    folder.goal -S=+281G -S=-282G --yes /mnt/d4/library/video/ ~/sync/video/
    lb file normalize --run ~/sync/
    files.casefold ~/sync/ --run

    organize.fish.all

    mam.update

    for f in /home/xk/.local/share/nicotine/usershares/*
        lb database import nicotine ~/lb/sites/todo/soulseek/(path basename $f).db $f
    end

    lb.refresh
    lb.rebuild.fts

    pip install --upgrade yt-dlp gallery-dl praw library

    ~/lb/sites/social/
    reddit-user-to-sqlite user BuonaparteII
    ~/j/social/
    for title in (sqlite --no-headers --raw-lines ~/lb/sites/social/reddit.db 'select permalink from comments' | sed 's|.*\/comments\/[^\/]*\/\(.*\)/.*|\1|' | tr / '#')
        set comment_id (string split '#' -f2 $title)
        sqlite --no-headers --raw-lines ~/lb/sites/social/reddit.db "select text from comments where permalink like '%$comment_id%'" >$title.md
    end
    for title in (sqlite --no-headers --raw-lines ~/lb/sites/social/reddit.db 'select permalink from posts' | sed 's|.*\/comments\/[^\/]*\/\(.*\)/.*|\1|')
        sqlite --no-headers --raw-lines ~/lb/sites/social/reddit.db "select text from posts where permalink like '%$title%' order by timestamp desc limit 1" >$title.md
    end
    fd -S-12b -tf -x rm
    lb database merge --pk id ~/lb/sites/social/reddit.db ~/lb/sites/social/BuonaparteII.db

    lb database merge online-local ~/lb/dl/video.db --yes
    lb database merge online-local ~/lb/dl/audio.db --yes

    tube.update
    for db in ~/lb/sites/*.db ~/lb/sites/manual/*.db
        lb database update links $db
    end

    cd (d dump/image/art/)
    gallery-dl --input-file (sed 's|^|https://www.instagram.com/\0|' ~/mc/91_New_Art-instagram.txt | shuf | head -15 | psub)

    cd (d dump/image/memes/)
    gallery-dl --input-file (sed 's|^|https://www.instagram.com/\0|' ~/mc/95_Memes-instagram.txt | shuf | head -15 | psub)

    cd (d dump/porn/image/)
    gallery-dl --input-file (sed 's|^|https://www.instagram.com/\0|' ~/mc/61_Photos_Unsorted-instagram.txt | shuf | head -15 | psub)
end
