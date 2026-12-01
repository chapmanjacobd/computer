function 22
    set name (path basename -- $argv)
    set ref "refs/copy/$name"
    
    git copy --diff-filter=C "$ref" "$argv"
    
    git copy --exists "$ref"..HEAD "$argv"
    and git update-ref "$ref" HEAD
end
