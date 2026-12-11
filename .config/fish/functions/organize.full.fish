function organize.full
    organize.fish.all
    organize.downloads

    lb.refresh
    lb.rebuild.fts

    lb.load
    yes | lb database dedupe media --fs ~/lb/fs/video.db -v
    yes | lb database dedupe media --fs ~/lb/fs/tax.db -v
    yes | lb database dedupe media --fs ~/lb/fs/audio.db -v

    ~/
    for dir in (nofs which -a d:/)*
        if test -d "$dir"
            "$dir"
            folders.empty.delete
        end
    end

    dsql.refresh.all
end
