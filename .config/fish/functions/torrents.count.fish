# Defined interactively
function torrents.count --wraps='lb filesystem torrents promote'
    lb filesystem torrents promote $argv -n 999999 --count -p | cut -d'#' -f2 | lines.sum
end
