# Defined interactively
function skippedworktree --wraps='git ls-files'
    git-ls --status S $argv
end
