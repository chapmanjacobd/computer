function worktree.switch --description 'Jump to a worktree selected with fzf'
    set -l target (command git-wt switch $argv)
    set -l rc $status
    test $rc -eq 0; or return $rc

    if test -n "$target"
        cd $target
    end
end
