# Defined interactively
function wip.commit.auto
    argparse y/yes -- $argv

    # Like cd: an optional directory argument selects the repository to commit.
    if test (count $argv) -gt 0
        cd $argv[1]
        or return
    end

    if test (git status --porcelain | count) -eq 0
        set _flag_yes true
    end

    git reset
    git add .

    set -l tree_oid (git write-tree)
    set -l parent_oid (git rev-parse HEAD)
    set -l msg (git-wip-message --staged)

    git --no-pager diff $parent_oid $tree_oid
    git --no-pager diff $parent_oid $tree_oid | grep -i TODO
    echo
    git --no-pager diff --stat $parent_oid $tree_oid
    echo
    git status
    echo $msg

    if set -q _flag_yes; or gum confirm --default=no
        set -l commit_oid (git commit-tree $tree_oid -p $parent_oid -S -m "$msg")
        git update-ref --create-reflog -m "wip.commit.auto: $msg" HEAD $commit_oid $parent_oid
        git pull
        git push
    end
end
