# Defined interactively
function tracked --wraps='git ls-files'
    git-ls --status H $argv
end
