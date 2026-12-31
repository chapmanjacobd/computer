# Defined interactively
function assumedunchanged --wraps='git ls-files'
    git-ls --status h $argv
end
