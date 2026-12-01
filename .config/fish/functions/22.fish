function 22
    set dest $argv[1]
    set ref "refs/copy/"(path basename -- $dest)

    git copy --new=ask "$ref"..HEAD $argv
    and git update-ref "$ref" HEAD
end
