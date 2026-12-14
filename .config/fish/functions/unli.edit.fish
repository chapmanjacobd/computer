function unli.edit --description 'Start OpenCode in the unli.xyz repository with static-site context'
    if contains -- -h $argv; or contains -- --help $argv
        printf '%s\n' \
            'Usage: unli.edit [URL] [REQUESTED CHANGE]' \
            '' \
            'Start OpenCode in the unli.xyz repository with static-site context.' \
            '' \
            'Examples:' \
            '    unli.edit' \
            "    unli.edit 'https://unli.xyz/' 'remove the old userstyles link'" \
            "    unli.edit 'https://unli.xyz/crosswalk/' 'page returns 404'"
        return 0
    end

    set -l repo $HOME/github/xk/unli.xyz
    if set -q UNLI_REPO
        set repo $UNLI_REPO
    end
    if not test -d $repo
        echo "missing unli.xyz repository: $repo" >&2
        return 1
    end

    set -l url $argv[1]
    set -l change $argv[2]

    set -l context "Work on the unli.xyz static site in $repo.
Read docs/static-site.md first.
The full legacy static tree is not in git; it lives at
/var/lib/unli/sites/unli.xyz on fcos2 (staging) and fcos1 (production).
Versioned text belongs in site/unli.xyz/.
Edit that tree, then run make site-publish to publish to staging, verify, and
promote to production.
Caddy serves static files only. Do not add PHP pages; a directory needs an
index.html entry point.
Ask before making a broad rewrite when the intended scope is unclear."

    if test -n "$url"
        set context "$context

URL: $url"
    else
        set context "$context

Ask me for the page URL and the change first."
    end

    if test -n "$change"
        set context "$context
Requested change: $change"
    end

    pushd $repo >/dev/null
    command opencode --prompt "$context"
    set -l result $status
    popd >/dev/null
    return $result
end
