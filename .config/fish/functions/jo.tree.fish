# Defined via `source`
function jo.tree
    set -l jobs .local/jobs/*
    if test (count $jobs) -eq 0
        return 0
    end

    set -l units
    for job in $jobs
        set -a units (path basename -- $job)
    end

    for pid in (systemctl --user show --value -p MainPID $units)
        if string match --quiet --regex '^[1-9][0-9]*$' -- $pid
            pstree -altp $pid
        end
    end
end
