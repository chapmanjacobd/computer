# Defined interactively
function torrents.count --wraps='lb torrent promote'
    lb torrent promote $argv -n 999999 --count -p | cut -d'#' -f2 | lines.sum
end
