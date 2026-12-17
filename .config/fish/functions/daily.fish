function daily
    ~/
    system.config.preset
    # rm ~/.ssh/control/*
    # pkill -f /.ssh/control/
    rm /run/user/1000/app/org.signal.Signal/.org.chromium.Chromium.*

    lb mv ~/sync/video/keep/ (d archive/video/keep/)
    mkdir ~/sync/video/keep/

    lb file normalize --run ~/sync/
    files.casefold ~/sync/ --run

    catt -d (lt.device) volume 0 && catt -d (lt.device) volume 40
    servers.ssh pip install --upgrade --pre yt-dlp[default,curl-cffi] yt-dlp-ejs
    pip install --upgrade pychromecast

    history.sync
    command trash-empty 10 -f

    ~/j/social/
    library database add tildes ~/lb/sites/social/tildes.db xk3 --cookies ~/.local/cookies-tildes-net.txt
    for title in (sqlite --no-headers --raw-lines ~/lb/sites/social/tildes.db 'select path from media' | sed 's|.*\(/\)||' | lines.nonblank | chars.no.quotes)
        sqlite --no-headers --raw-lines ~/lb/sites/social/tildes.db "select text from media where path like '%$title'" >$title.html
    end
    for group in (sqlite --no-headers --raw-lines ~/lb/sites/social/tildes.db 'select distinct topic_group from media')
        set group_name (string sub --start 2 -- $group)
        sqlite --no-headers --raw-lines ~/lb/sites/social/tildes.db "select path from media where topic_group = '$group' and path not like 'https://tildes.net/%' and text is null" >>$group_name.list
    end
    fd -S-12b -tf -x rm
    ~/j/
    git add .
    file.urls.titles.preserve
    git add .
    files.urls.fill.web.titles (files.urls)
    organize.fish.all

    library database download ~/lb/dl/audio.db --audio --prefix (d dump/audio/) -w m.time_modified=0

    lb database add hackernews --oldest /mnt/d6/archive/text/web/hackernews/hn.db

    files.casefold ~/sync/ --run
    priv.daily
end
