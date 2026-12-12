function viu --description 'View images, with tail-style headers when given multiple files'
    set -l opts
    set -l files
    set -l end_of_opts 0
    set -l want_value 0

    for arg in $argv
        if test $want_value -eq 1
            set -a opts $arg
            set want_value 0
            continue
        end

        if test $end_of_opts -eq 1
            set -a files $arg
            continue
        end

        switch $arg
            case --
                set end_of_opts 1
            case -
                # Standard input is a file argument, not an option.
                set -a files $arg
            case -w --width -h --height -x -y -f --frame-rate
                # Options that take a separate value, which must not be
                # mistaken for a file name.
                set -a opts $arg
                set want_value 1
            case '-*'
                set -a opts $arg
            case '*'
                set -a files $arg
        end
    end

    # Keep viu's own per-image naming when asked for it.
    set -l named 0
    for opt in $opts
        if string match -qr -- '^--(name|caption)$|^-[a-zA-Z]*[nc]' $opt
            set named 1
        end
    end

    if test $named -eq 1; or test (count $files) -le 1
        command viu $opts $files
        return
    end

    set -l first 1
    set -l ret 0

    for file in $files
        if test $first -eq 0
            printf '\n'
        end
        set first 0

        if test "$file" = -
            printf '==> standard input <==\n'
        else
            printf '==> %s <==\n' "$file"
        end

        command viu $opts $file
        or set ret $status
    end

    return $ret
end
