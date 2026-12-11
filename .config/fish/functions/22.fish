function 22
    set dest "$argv[1]"
    set ref "refs/copy/"(path basename -- "$dest")
    set base (git rev-parse --verify --quiet "$ref")
    set policies --add=ask --rename=ask --copy=ask --modify=ask

    if test -n "$base"
        git copy $policies "$base"..HEAD "$argv"
    else
        # First run for this destination: there is no cursor yet, so copy the
        # whole history. Later runs use the ref written below.
        git copy $policies (git rev-list --reverse HEAD) "$argv"
    end
    and git update-ref --create-reflog -m "22: advance copy cursor" "$ref" HEAD
end
