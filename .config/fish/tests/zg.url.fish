# Tests for zg GitHub pull request and Actions URL support.
# Run with: fishtape ~/.config/fish/tests/zg.url.fish

source $__fish_config_dir/functions/zg.fish

set -g zg_url_base (mktemp -d)
function zg_url_cleanup --on-event fish_exit
    set -q zg_url_base[1]
    and command rm -rf -- "$zg_url_base"
end

set -g zg_url_home $zg_url_base/home
set -g zg_url_zo $zg_url_base/zoxide
set -g zg_url_bin $zg_url_base/bin
mkdir -p $zg_url_home $zg_url_zo $zg_url_bin
set -gx _ZO_DATA_DIR $zg_url_zo

printf '#!/bin/sh\nprintf "%%s\\n" "$ZG_TEST_BRANCH"\n' >$zg_url_bin/gh
chmod +x $zg_url_bin/gh

function zg_url_make_repo --argument-names name
    set -l repo $zg_url_base/$name
    git init -q --initial-branch=main $repo
    git -C $repo config user.email test@example.com
    git -C $repo config user.name test
    git -C $repo commit -q --allow-empty -m init
    git -C $repo remote add origin git@github.com:acme/$name.git
    command zoxide add -- $repo
    printf '%s\n' $repo
end

set -g zg_url_existing_repo (zg_url_make_repo existing)
set -g zg_url_existing_sha (git -C $zg_url_existing_repo rev-parse HEAD)
set -g zg_url_existing_wt $zg_url_base/existing-worktree
git init -q --bare $zg_url_base/existing-remote.git
git -C $zg_url_existing_repo config "url.$zg_url_base/existing-remote.git.insteadOf" git@github.com:acme/existing.git
git -C $zg_url_existing_repo push -q origin HEAD:refs/heads/main
git -C $zg_url_existing_repo push -q origin HEAD:refs/pull/42/head
git -C $zg_url_existing_repo worktree add -q -b pr-existing $zg_url_existing_wt HEAD

git init -q --initial-branch=main $zg_url_base/created
git -C $zg_url_base/created config user.email test@example.com
git -C $zg_url_base/created config user.name test
git -C $zg_url_base/created commit -q --allow-empty -m init
git -C $zg_url_base/created checkout -q -b pr-source
git -C $zg_url_base/created commit -q --allow-empty -m 'PR change'
set -g zg_url_created_sha (git -C $zg_url_base/created rev-parse HEAD)
git -C $zg_url_base/created checkout -q main
git -C $zg_url_base/created branch -D pr-source >/dev/null 2>&1
git init -q --bare $zg_url_base/created-remote.git
git -C $zg_url_base/created push -q $zg_url_base/created-remote.git HEAD:refs/heads/main
git -C $zg_url_base/created push -q $zg_url_base/created-remote.git $zg_url_created_sha:refs/pull/77/head
git -C $zg_url_base/created remote add origin git@github.com:acme/created.git
git -C $zg_url_base/created config "url.$zg_url_base/created-remote.git.insteadOf" git@github.com:acme/created.git
command zoxide add -- $zg_url_base/created

function zg_url_parse_fields --argument-names url
    _worktree_parse_pr_url $url | string replace \t '|'
end

function zg_url_case --argument-names branch url
    set -lx PATH $zg_url_bin $PATH
    set -lx HOME $zg_url_home
    set -lx ZG_TEST_BRANCH $branch
    set -l old $PWD
    cd $zg_url_base
    zg $url
    set -l rc $status
    set -l dir (pwd)
    set -l head (git -C $dir rev-parse HEAD 2>/dev/null)
    cd $old
    printf '%s %s %s\n' $rc $dir $head
end

@test "parses a GitHub PR URL with query and fragment" (zg_url_parse_fields 'https://github.com/acme/widget/pull/4643?email_source=x&token=y#discussion') = 'github.com/acme/widget|4643'
@test "parses an http PR URL with a trailing path" (zg_url_parse_fields 'http://www.github.com/acme/widget/pull/9/files') = 'github.com/acme/widget|9'
@test "parses a GitHub Actions job URL with a PR query" (zg_url_parse_fields 'https://github.com/iiab/calibre-web/actions/runs/52179576091/job/161353551684?pr=387') = 'github.com/iiab/calibre-web|387'
@test "parses a GitHub Actions run URL with other query parameters" (zg_url_parse_fields 'https://github.com/acme/widget/actions/runs/123?check_suite_id=9&pr=77#logs') = 'github.com/acme/widget|77'
@test "rejects an Actions URL without a PR number" (_worktree_parse_pr_url 'https://github.com/acme/widget/actions/runs/123/job/456'; echo $status) = 1
@test "rejects a non-pull GitHub URL" (_worktree_parse_pr_url 'https://github.com/acme/widget/issues/1'; echo $status) = 1
@test "normalizes scp-style remotes" (_worktree_remote_url_id 'git@github.com:acme/widget.git') = 'github.com/acme/widget'
@test "normalizes https remotes and trailing slash" (_worktree_remote_url_id 'https://github.com/ACME/Widget/') = 'github.com/acme/widget'
@test "normalizes ssh-scheme remotes" (_worktree_remote_url_id 'ssh://git@github.com/acme/widget.git') = 'github.com/acme/widget'
@test "finds a local repository by remote identity" (_worktree_find_repo_by_id github.com/acme/existing) = $zg_url_existing_repo
@test "jumps to an existing PR worktree" (zg_url_case pr-existing 'https://github.com/acme/existing/pull/42?email_source=x#frag') = "0 $zg_url_existing_wt $zg_url_existing_sha"
@test "configures tracking for an existing PR worktree" (git -C $zg_url_existing_repo config --get branch.pr-existing.remote) = origin
@test "configures the PR ref for an existing PR worktree" (git -C $zg_url_existing_repo config --get branch.pr-existing.merge) = refs/pull/42/head
@test "pulls an existing PR worktree" (git -C $zg_url_existing_wt pull --ff-only -q; echo $status) = 0
@test "jumps to an existing PR worktree from an Actions URL" (zg_url_case pr-existing 'https://github.com/acme/existing/actions/runs/100/job/200?pr=42') = "0 $zg_url_existing_wt $zg_url_existing_sha"
@test "creates a missing PR worktree from the PR ref" (zg_url_case pr-created 'https://github.com/acme/created/pull/77') = "0 $zg_url_home/.git-worktrees/created/pr-created $zg_url_created_sha"
@test "configures tracking for a new PR worktree" (git -C $zg_url_base/created config --get branch.pr-created.remote) = origin
@test "configures the PR ref for a new PR worktree" (git -C $zg_url_base/created config --get branch.pr-created.merge) = refs/pull/77/head
@test "pulls a new PR worktree" (git -C $zg_url_home/.git-worktrees/created/pr-created pull --ff-only -q; echo $status) = 0
