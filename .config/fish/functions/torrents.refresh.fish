# Defined interactively
function torrents.refresh
    set call_dir (pwd)
    tempdir
    for s in (servers.ssh.connectable $servers)
        set urls (ssh -T $s qbt.torrents.refresh)
        if test -n "$urls"
            lb links download --cookies-from-browser firefox --path-include /download/torrent/ -- $urls
            ssh -T $s lb torrent info --tagged library-refresh --untag library-refresh --start
        end
    end
    trash (pwd)
    cd $call_dir
end
