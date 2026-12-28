function __fish_git_custom_github_owners --description 'List GitHub owners from remotes'
    set -l seen
    for line in (git remote -v 2>/dev/null)
        set -l owner (string replace -rf '^[^\t]+\t\S*github\.com[:/]([^/]+)/([^/#]+?)(?:\.git)?\s+\(fetch\)$' '$1' -- $line)
        test -n "$owner"; or continue
        contains -- $owner $seen; and continue
        set -a seen $owner
        printf '%s\t%s\n' $owner 'GitHub owner'
    end
end
