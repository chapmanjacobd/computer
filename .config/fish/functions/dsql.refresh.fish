# Defined interactively
function dsql.refresh
    set -l name (path basename "$argv")

    set joblog (mktemp)
    for m in $argv/*
        echo lb db add fs --filesystem ~/disks/"$name.fs.duckdb" "$m"
    end | parallel --shuf --joblog "$joblog"
    parallel --retry-failed --joblog "$joblog" -j1
end
