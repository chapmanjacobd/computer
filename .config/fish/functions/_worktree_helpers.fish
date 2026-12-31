# Shared helpers for z.fish and zg.fish. Config sources z.fish after zoxide
# init, and z.fish loads this file, so the helpers are normally always present.

# Print the main repository root for a directory, even when the directory is
# inside a linked worktree.
function _worktree_repo_root --argument-names dir
    set -l common (git -C "$dir" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)
    or return 1

    if test (basename "$common") = .git
        dirname "$common"
    else
        echo "$common"
    end
end

# Normalize a git remote URL to a lowercase "host/owner/repo" identity.
function _worktree_remote_url_id --argument-names url
    set -l host
    set -l path

    if set -l match (string match -r '^(?:https?|git|ssh)://(?:[^@/]+@)?([^/]+)/(.+)$' -- $url)
        set host $match[2]
        set path $match[3]
    else if set -l match (string match -r '^(?:[^@/]+@)?([^/:]+):(.+)$' -- $url)
        set host $match[2]
        set path $match[3]
    else
        return 1
    end

    set path (string replace -r '^/+' '' -- $path)
    set path (string replace -r '/+$' '' -- $path)
    set path (string replace -r '\.git$' '' -- $path)
    if test -z "$host"; or test -z "$path"
        return 1
    end

    string lower -- "$host/$path"
    return 0
end

# Parse a GitHub pull request or Actions run/job URL and print the PR it
# belongs to as "host/owner/repo<TAB>number". Actions URLs carry the PR number
# in a query string, for example ?pr=387.
function _worktree_parse_pr_url --argument-names url
    set -l clean (string replace -r '[?#].*$' '' -- $url)
    set -l match (string match -r '^https?://([^/]+)/([^/]+)/([^/]+)/(pull/[0-9]+|actions/runs/[0-9]+(?:/job/[0-9]+)?)(?:/.*)?$' -- $clean)
    or return 1

    set -l host (string lower -- $match[2])
    set host (string replace -r '^www\.' '' -- $host)
    if test "$host" != github.com
        return 1
    end

    set -l route $match[5]
    set -l number
    if string match -qr '^pull/' -- $route
        set number (string replace -r '^pull/' '' -- $route)
    else
        set -l query ''
        if set -l query_match (string match -r '\?([^#]*)' -- $url)
            set query $query_match[2]
        end
        for param in (string split '&' -- $query)
            if string match -qr '^pr=[0-9]+$' -- $param
                set number (string replace -r '^pr=' '' -- $param)
                break
            end
        end
        if test -z "$number"
            return 1
        end
    end

    set -l id (string lower -- "$host/$match[3]/$match[4]")
    printf '%s\t%s\n' $id $number
end

# Print the name of the first remote in repo whose configured URL matches an
# identity from _worktree_remote_url_id.
function _worktree_remote_for_id --argument-names repo target
    for line in (git -C "$repo" config --get-regexp '^remote\..*\.url$' 2>/dev/null)
        set -l parts (string split -m1 ' ' -- $line)
        test (count $parts) -ge 2; or continue

        set -l name (string replace -r '^remote\.(.*)\.url$' '$1' -- $parts[1])
        set -l id (_worktree_remote_url_id $parts[2])
        if test "$id" = "$target"
            printf '%s\n' $name
            return 0
        end
    end

    return 1
end

# Find the local repository whose remote matches a host/owner/repo identity.
function _worktree_find_repo_by_id --argument-names id
    set -l repo_name (basename -- $id)
    set -l roots
    set -l matches

    set -l current (_worktree_repo_root (pwd))
    if test -n "$current"
        set -a roots $current
        if _worktree_remote_for_id $current $id >/dev/null
            set -a matches $current
        end
    end

    # Match the repository name first because it narrows the zoxide list from
    # hundreds of directories to a handful. Fall back to every indexed path in
    # case the local clone directory was renamed.
    for scope in narrow all
        set -l dirs
        if test "$scope" = narrow
            set dirs (command zoxide query --list -- $repo_name 2>/dev/null)
        else
            set dirs (command zoxide query --list 2>/dev/null)
        end

        for dir in $dirs
            test -d "$dir"; or continue
            set -l root (_worktree_repo_root "$dir")
            test -n "$root"; or continue
            if contains -- $root $roots
                continue
            end
            set -a roots $root
            if _worktree_remote_for_id $root $id >/dev/null
                set -a matches $root
            end
        end

        if test (count $matches) -gt 0
            break
        end
    end

    if test (count $matches) -eq 0
        return 1
    else if test (count $matches) -eq 1
        printf '%s\n' $matches[1]
        return 0
    end

    set -l selection (printf '%s\n' $matches | fzf \
        --select-1 \
        --exit-0 \
        --header 'Select repository' \
        --preview 'git -C {} status -sb; echo "---"; git -C {} worktree list' \
        --preview-window 'right:60%')
    test -n "$selection"; or return 1
    printf '%s\n' "$selection"
end

# Resolve a pull request's head branch name with the GitHub CLI.
function _worktree_pr_branch --argument-names slug number
    set -l branch (command gh pr view $number --repo $slug --json headRefName --jq .headRefName)
    set -l rc $status
    if test $rc -ne 0; or test -z "$branch"
        return 1
    end
    printf '%s\n' $branch
end

# Configure a PR branch so `git pull` fetches the PR head ref. GitHub exposes
# pull request refs separately from branch refs, so the fetch and merge refs
# need to be configured explicitly.
function _worktree_track_pr --argument-names repo branch remote number
    if git -C "$repo" config --get "branch.$branch.remote" >/dev/null 2>&1
        return 0
    end

    set -l fetch_spec "+refs/pull/$number/head:refs/remotes/$remote/pull/$number/head"
    set -l has_fetch_spec 0
    for existing in (git -C "$repo" config --get-all "remote.$remote.fetch" 2>/dev/null)
        if test "$existing" = "$fetch_spec"
            set has_fetch_spec 1
            break
        end
    end

    if test $has_fetch_spec -eq 0
        git -C "$repo" config --add "remote.$remote.fetch" "$fetch_spec"
        or begin
            echo "zg: failed to configure PR fetch ref for #$number" >&2
            return 1
        end
    end

    git -C "$repo" config "branch.$branch.remote" "$remote"
    or begin
        echo "zg: failed to configure PR remote for $branch" >&2
        return 1
    end
    git -C "$repo" config "branch.$branch.merge" "refs/pull/$number/head"
    or begin
        echo "zg: failed to configure PR ref for $branch" >&2
        return 1
    end
end

# Return 0 when the worktree path or its branch contains every keyword.
# zoxide only matches path components, so this also makes a branch name
# searchable when the worktree directory is not named after it.
function _worktree_root_matches --argument-names path branch
    set -l text (string lower -- "$path $branch")

    for keyword in $argv[3..-1]
        set -l needle (string lower -- $keyword)
        test -n "$needle"; or continue
        test (string replace -a -- $needle '' $text) != "$text"; or return 1
    end

    return 0
end

# Print "branch<TAB>path" for every attached worktree.
function _worktree_list --argument-names repo
    set -l path ''
    set -l branch ''

    for line in (git -C "$repo" worktree list --porcelain 2>/dev/null)
        if string match -q 'worktree *' -- $line
            set path (string replace -r '^worktree ' '' -- $line)
        else if string match -q 'branch refs/heads/*' -- $line
            set branch (string replace -r '^branch refs/heads/' '' -- $line)
        else if test -z "$line"
            if test -n "$path"; and test -n "$branch"
                printf '%s\t%s\n' $branch $path
            end
            set path ''
            set branch ''
        end
    end

    if test -n "$path"; and test -n "$branch"
        printf '%s\t%s\n' $branch $path
    end
end

# Print "branch<TAB>kind<TAB>detail" rows for fzf. Worktrees come first, then
# local branches, then remote-tracking branches whose local branch is missing.
function _worktree_branch_rows --argument-names repo
    set -l seen

    for row in (_worktree_list "$repo")
        set -l parts (string split \t -- $row)
        printf '%s\tworktree\t%s\n' $parts[1] $parts[2]
        set -a seen $parts[1]
    end

    for branch in (git -C "$repo" for-each-ref --sort=-committerdate --format='%(refname:short)' refs/heads/ 2>/dev/null)
        if not contains -- $branch $seen
            printf '%s\tlocal\t%s\n' $branch ''
            set -a seen $branch
        end
    end

    for full_ref in (git -C "$repo" for-each-ref --sort=-committerdate --format='%(refname)' refs/remotes/ 2>/dev/null)
        set -l ref (string replace -r '^refs/remotes/' '' -- $full_ref)
        if string match -q '*/HEAD' -- $ref
            continue
        end

        set -l short (string replace -r '^[^/]+/' '' -- $ref)
        if not contains -- $short $seen
            printf '%s\tremote\t%s\n' $ref $short
            set -a seen $short
        end
    end
end

# Resolve a zoxide query to a unique git repository root.
function _worktree_pick_repo --argument-names query
    if test (count $query) -eq 1; and test -d "$query[1]"
        _worktree_repo_root "$query[1]"
        return
    end

    # Split quoted queries back into zoxide keywords. Whole-path queries were
    # handled above, so this only affects multi-word repository searches.
    set -l keywords
    for word in $query
        set -a keywords (string split -n ' ' -- $word)
    end

    set -l dirs
    if test (count $keywords) -gt 0
        set -a dirs (command zoxide query --list -- $keywords 2>/dev/null | head -n 200)
    else
        set -a dirs (command zoxide query --list 2>/dev/null | head -n 200)
    end

    set -l roots
    for dir in $dirs
        test -d "$dir"; or continue

        set -l root (_worktree_repo_root "$dir")
        if test -n "$root"; and not contains -- $root $roots
            set -a roots $root
        end
    end

    if test (count $roots) -eq 0
        return 1
    else if test (count $roots) -eq 1
        printf '%s\n' $roots[1]
        return 0
    end

    set -l selection (printf '%s\n' $roots | fzf \
        --select-1 \
        --exit-0 \
        --header 'Select repository' \
        --preview 'git -C {} status -sb; echo "---"; git -C {} worktree list' \
        --preview-window 'right:60%')

    test -n "$selection"; or return 1
    printf '%s\n' $selection
end

# Pick a branch, or accept a typed branch name as a new branch.
function _worktree_pick_branch --argument-names repo query
    set -l rows (_worktree_branch_rows "$repo")
    if test (count $rows) -eq 0
        return 1
    end

    set -lx ZW_REPO $repo
    set -l out (printf '%s\n' $rows | fzf \
        --delimiter=\t \
        --nth=1 \
        --with-nth=1,2 \
        --query "$query" \
        --print-query \
        --select-1 \
        --exit-0 \
        --header "Branch in "(basename "$repo")" | type a new branch name to create it" \
        --preview 'git -C "$ZW_REPO" log --oneline --graph --decorate --color=always -n 15 {1}; if test "{2}" = worktree; printf "\n--- worktree ---\n"; git -C {3} status -sb; end' \
        --preview-window 'right:60%')
    set -l fzf_status $status

    # fzf returns 1 when Enter is pressed with no matching row; that is how a
    # typed new branch arrives. Esc and real failures must not create anything.
    if test $fzf_status -ne 0; and test $fzf_status -ne 1
        return 1
    end

    set -l lines (string split \n -- $out)
    set -l typed $lines[1]
    set -l chosen $lines[2]

    if test -n "$chosen"
        set -l parts (string split \t -- $chosen)
        printf '%s\n' $parts[1]
        return 0
    end

    if test -n "$typed"
        printf '%s\n' $typed
        return 0
    end

    return 1
end

# Find the origin default branch, preferring it over the local default.
function _worktree_default_branch --argument-names repo
    set -l ref (git -C "$repo" symbolic-ref --quiet --short refs/remotes/origin/HEAD 2>/dev/null)
    if test -n "$ref"
        string replace -r '^origin/' '' -- $ref
        return 0
    end

    for candidate in main master
        if git -C "$repo" show-ref --verify --quiet refs/remotes/origin/$candidate
            echo $candidate
            return 0
        end
    end

    for candidate in main master
        if git -C "$repo" show-ref --verify --quiet refs/heads/$candidate
            echo $candidate
            return 0
        end
    end

    set -l init (git -C "$repo" config --get init.defaultBranch 2>/dev/null)
    if test -n "$init"; and git -C "$repo" show-ref --verify --quiet refs/heads/$init
        echo $init
        return 0
    end

    set -l current (git -C "$repo" symbolic-ref --quiet --short HEAD 2>/dev/null)
    if test -n "$current"
        echo $current
        return 0
    end

    return 1
end

# Jump to the branch worktree, creating it when necessary.
function _worktree_ensure --argument-names repo branch base_ref
    set -l local_branch $branch
    set -l remote_ref ''

    if not git -C "$repo" show-ref --verify --quiet refs/heads/$branch
        if test -z "$base_ref"
            if string match -q '*/*' -- $branch; and git -C "$repo" show-ref --verify --quiet refs/remotes/$branch
                set remote_ref $branch
                set local_branch (string replace -r '^[^/]+/' '' -- $branch)
            else
                for full_ref in (git -C "$repo" for-each-ref --format='%(refname)' refs/remotes/ 2>/dev/null)
                    set -l ref (string replace -r '^refs/remotes/' '' -- $full_ref)
                    if string match -q '*/HEAD' -- $ref
                        continue
                    end

                    set -l short (string replace -r '^[^/]+/' '' -- $ref)
                    if test "$short" = "$branch"
                        set remote_ref $ref
                        set local_branch $branch
                        break
                    end
                end
            end
        end
    end

    if not git -C "$repo" check-ref-format --branch "$local_branch" >/dev/null 2>&1
        echo "worktree: invalid branch name: $local_branch" >&2
        return 2
    end

    # The branch may already be checked out in any worktree, including the main
    # checkout. This also handles a branch passed as "origin/name".
    for row in (_worktree_list "$repo")
        set -l parts (string split \t -- $row)
        if test "$parts[1]" = "$local_branch"
            command zoxide add -- $parts[2] 2>/dev/null
            cd $parts[2]
            return 0
        end
    end

    set -l wt_path "$HOME/.git-worktrees/"(basename "$repo")"/$local_branch"
    if test -e "$wt_path"
        echo "worktree: path already exists but is not registered: $wt_path" >&2
        return 1
    end
    mkdir -p (dirname "$wt_path")

    set -l add_status
    if git -C "$repo" show-ref --verify --quiet refs/heads/$local_branch
        git -C "$repo" worktree add -q -- $wt_path $local_branch
        set add_status $status
    else if test -n "$base_ref"
        git -C "$repo" worktree add -q -b $local_branch -- $wt_path $base_ref
        set add_status $status
    else if test -n "$remote_ref"
        git -C "$repo" worktree add -q --track -b $local_branch -- $wt_path $remote_ref
        set add_status $status
    else
        if git -C "$repo" remote get-url origin >/dev/null 2>&1
            printf 'worktree: fetching origin...\n' >&2
            git -C "$repo" fetch -q --prune origin
            or printf 'worktree: fetch failed; using existing refs\n' >&2
        end

        set -l default (_worktree_default_branch "$repo")
        set -l base HEAD
        if test -n "$default"
            if git -C "$repo" show-ref --verify --quiet refs/remotes/origin/$default
                set base origin/$default
            else if git -C "$repo" show-ref --verify --quiet refs/heads/$default
                set base $default
            end
        end

        git -C "$repo" worktree add -q -b $local_branch -- $wt_path $base
        set add_status $status
    end

    if test $add_status -ne 0
        echo "worktree: failed to create worktree" >&2
        return $add_status
    end

    command zoxide add -- $wt_path 2>/dev/null
    printf 'worktree: created %s\n' $wt_path >&2
    cd $wt_path
end
