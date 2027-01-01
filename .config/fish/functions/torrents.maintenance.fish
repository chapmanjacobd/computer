function torrents.maintenance
    set hosts (servers.ssh.connectable $servers | grep -v pakon | sed "s|\$|:8888|")

    lb torrent dedupe --hashes -v 127.0.0.1:8080 $hosts
    lb torrent dedupe -v 127.0.0.1:8080 $hosts

    torrents.refresh

    # tag items
    for s in 127.0.0.1:8080 $hosts
        lb torrent exfoliate --host $s
        lb torrent trumped --host $s
    end
    # remove tagged items
    for s in (servers.ssh.connectable $servers)
        for tag in library-stalled library-tracker-deleted
            ssh -T $s library torrent info --tagged $tag --stop --delete-incomplete --move dump --delete-rows
        end
    end

    servers.ssh lb torrent info --ul --no-any-exists --no-checking --no-errored --move dump --delete-rows -v -pa

    servers.qb lb torrent info --dl --no-stopped --downloaded=+0 --time-active=+1days --force-start -pa >/dev/null
    servers.qb lb torrent info --ul --no-stopped --no-force-start -pa >/dev/null
end
