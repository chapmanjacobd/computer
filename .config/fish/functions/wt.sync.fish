# Defined interactively
function wt.sync --wraps='lb'
    lb relmv (wtd $argv -pf | string match -r '^/mnt/d[0-9]+/check/.*') ~/sync/video/ -v
end
