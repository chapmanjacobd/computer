# Defined interactively
function torrents.size --wraps='lb filesystem torrents promote'
    lb filesystem torrents promote $argv -n 999999 -p | cut -d'#' -f2 | lines.humansize.sum
end
