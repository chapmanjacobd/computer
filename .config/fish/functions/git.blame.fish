function git.blame --wraps='git-diff-blame' --description 'Show diff hunks with blame metadata'
    git-diff-blame $argv | delta --syntax-theme GitHub --max-line-length 1024
    set -l pipeline_status $pipestatus
    return $pipeline_status[1]
end
