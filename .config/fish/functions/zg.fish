if not functions -q _worktree_ensure
    source $__fish_config_dir/functions/_worktree_helpers.fish
end

function _zg_open_url --argument-names url
    set -l parsed (_worktree_parse_pr_url $url)
    if test $status -ne 0; or test -z "$parsed"
        echo "zg: unsupported URL: $url" >&2
        return 2
    end

    set -l parts (string split \t -- $parsed)
    set -l id $parts[1]
    set -l number $parts[2]
    set -l repo (_worktree_find_repo_by_id $id)
    if test -z "$repo"
        echo "zg: no local repository found for $id" >&2
        return 1
    end

    set -l slug (string replace -r '^[^/]+/' '' -- $id)
    set -l branch (_worktree_pr_branch $slug $number)
    if test -z "$branch"
        echo "zg: could not determine branch for PR #$number in $slug" >&2
        return 1
    end

    set -l remote (_worktree_remote_for_id $repo $id)
    if test -z "$remote"
        echo "zg: no remote matching $id in $repo" >&2
        return 1
    end

    set -l base_ref
    if not git -C "$repo" show-ref --verify --quiet "refs/heads/$branch"
        if not git -C "$repo" fetch -q -- $remote refs/pull/$number/head
            echo "zg: failed to fetch PR #$number from $remote" >&2
            return 1
        end
        set base_ref FETCH_HEAD
    end

    _worktree_ensure $repo $branch $base_ref
    set -l ensure_status $status
    if test $ensure_status -ne 0
        return $ensure_status
    end

    _worktree_track_pr $repo $branch $remote $number
end

function zg --argument-names query --description 'Jump to or create a worktree for a branch or GitHub PR/Actions URL'
    if test (count $argv) -gt 1
        echo 'zg: too many arguments' >&2
        return 2
    end

    if test "$query" = -
        set -l repo (_worktree_repo_root (pwd))
        if test -z "$repo"
            echo 'zg: not inside a git repository' >&2
            return 1
        end
        prevd
        return
    end

    if string match -qr '^https?://' -- "$query"
        _zg_open_url $query
        return
    end

    set -l repo (_worktree_repo_root (pwd))
    if test -z "$repo"
        echo 'zg: not inside a git repository' >&2
        return 1
    end

    # An exact worktree, local branch, or remote branch name jumps straight
    # there. Partial matches go through fzf, and typed non-matches can create a
    # new branch.
    set -l branch
    if test -n "$query"
        for row in (_worktree_branch_rows "$repo")
            set -l parts (string split \t -- $row)
            if test "$parts[1]" = "$query"
                set branch $parts[1]
                break
            else if test "$parts[2]" = remote; and test "$parts[3]" = "$query"
                set branch $parts[1]
                break
            end
        end
    end

    if test -z "$branch"
        set branch (_worktree_pick_branch "$repo" "$query")
        or return 0
    end

    _worktree_ensure "$repo" "$branch"
end
