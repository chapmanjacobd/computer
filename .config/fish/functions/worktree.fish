function worktree --description 'Run a git-wt subcommand and cd to its printed path'
    set -l target (command git-wt $argv)
    set -l rc $status
    test $rc -eq 0; or return $rc

    if test -n "$target"; and test -d "$target"
        cd $target
    end
end
