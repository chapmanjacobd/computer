function _22_copy_to
    set -l dest (realpath -- "$argv[1]")
    or return 1
    if not test -d "$dest"
        echo "22: destination is not a directory: $dest" >&2
        return 2
    end

    set -l ref "refs/copy/"(path basename -- "$dest")
    set -l base (git rev-parse --verify --quiet "$ref")
    set -l head (git rev-parse --verify HEAD)
    set -l copy_options --no-op-ok --add=ask $argv[2..-1]

    if test "$base" = "$head"
        echo "22: $dest is already up to date"
        return 0
    end

    if test -n "$base"
        git copy $copy_options "$base"..HEAD "$dest"
    else
        # First run for this destination: there is no cursor yet, so copy the
        # whole history. Later runs use the ref written below.
        git copy $copy_options (git rev-list --reverse HEAD) "$dest"
    end
    or return $status

    git update-ref --create-reflog -m "22: advance copy cursor" "$ref" HEAD
end

function 22
    if test (count $argv) -lt 1
        echo "usage: 22 DESTINATION [git-copy options]" >&2
        return 2
    end
    _22_copy_to $argv
end
