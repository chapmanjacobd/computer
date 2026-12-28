function mpv.playlist --description 'Browse directory files in mpv; n trashes, o keeps, arrows navigate'
    set -l inputs $argv
    if test (count $inputs) -eq 0
        set inputs .
    end

    set -l files
    for input in $inputs
        set -l target (command realpath -e -- "$input" 2>/dev/null)
        if test $status -ne 0
            printf 'mpv.playlist: no such path: %s\n' "$input" >&2
            return 1
        end
        if test -d "$target"
            set -a files (find "$target" -maxdepth 1 -type f -print0 | sort -z | string split0)
        else
            set -a files "$target"
        end
    end

    if test (count $files) -eq 0
        printf 'mpv.playlist: no files to view\n' >&2
        return 1
    end

    mpv --profile=explore $files
end
