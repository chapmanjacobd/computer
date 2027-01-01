# Defined interactively
function torrents.size --wraps='lb torrent promote'
    lb torrent promote $argv -n 999999 -p | cut -d'#' -f2 | lines.humansize.sum
end
