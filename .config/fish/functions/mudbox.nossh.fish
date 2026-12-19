function mudbox.nossh --description 'Run a command with sensitive files hidden, including SSH credentials'
    # Do not let a host preload access files before bwrap creates the namespace.
    set -lx LD_PRELOAD

    if test (count $argv) -eq 0
        printf 'mudbox.nossh: command required\n' >&2
        return 2
    end
    if not command -q bwrap
        printf 'mudbox.nossh: bwrap is required\n' >&2
        return 1
    end

    set -l mudbox_home (command realpath -e -- "$HOME")
    if test $status -ne 0
        printf 'mudbox.nossh: home directory does not exist: %s\n' "$HOME" >&2
        return 1
    end
    set -l mudbox_workdir (command realpath -e -- "$PWD")
    if test $status -ne 0
        printf 'mudbox.nossh: current directory does not exist: %s\n' "$PWD" >&2
        return 1
    end

    set -l mudbox_env
    set -l mudbox_command (command basename -- "$argv[1]")
    if test "$mudbox_command" = copilot; or test "$mudbox_command" = opencode
        if not set -q COPILOT_GITHUB_TOKEN[1]; and not set -q GH_TOKEN[1]; and not set -q GITHUB_TOKEN[1]
            set -l mudbox_copilot_token (command gh auth token 2>/dev/null)
            if test $status -eq 0; and test -n "$mudbox_copilot_token"
                set --append mudbox_env --setenv COPILOT_GITHUB_TOKEN "$mudbox_copilot_token"
            end
        end
    end

    # Keep this list explicit so new credentials can be added without
    # accidentally hiding unrelated configuration.
    set -l mudbox_blocked_files \
        "$mudbox_home/.pypirc" \
        "$mudbox_home/.netrc" \
        "$mudbox_home/.git-credentials" \
        "$mudbox_home/.npmrc" \
        "$mudbox_home/.cargo/credentials.toml" \
        "$mudbox_home/.config/git/credentials" \
        "$mudbox_home/.config/pip/pip.conf" \
        "$mudbox_home/.docker/config.json" \
        "$mudbox_home/.aws/credentials" \
        "$mudbox_home/.config/gh/hosts.yml" \
        "$mudbox_home/.config/gcloud/application_default_credentials.json" \
        "$mudbox_home/.config/pypoetry/auth.toml" \
        "$mudbox_home/.config/rclone/rclone.conf" \
        "$mudbox_home/.terraform.d/credentials.tfrc.json" \
        "$mudbox_home/.config/containers/auth.json" \
        "$mudbox_home/.kube/config"

    for mudbox_path in \
        "$mudbox_home/.ssh"/id_* \
        "$mudbox_home/.ssh"/*_key* \
        "$mudbox_home/.ssh"/known_hosts* \
        "$mudbox_home/.ssh"/authorized_keys* \
        "$mudbox_home/.ssh"/*.pem \
        "$mudbox_home/.ssh"/*.key
        if test -e "$mudbox_path"
            set --append mudbox_blocked_files "$mudbox_path"
        end
    end

    set -l mudbox_blocked_dirs
    for mudbox_path in \
        "$mudbox_home/.ssh/control" \
        "$mudbox_home/.gnupg" \
        "$mudbox_home/.password-store"
        if test -d "$mudbox_path"
            set --append mudbox_blocked_dirs "$mudbox_path"
        end
    end

    # Bind the host root so this remains a blocklist rather than an allowlist.
    # A separate PID namespace prevents reaching the host filesystem through
    # another process's /proc/<pid>/root.
    set -l mudbox_mounts --bind / /
    for mudbox_path in $mudbox_blocked_dirs
        set --append mudbox_mounts --tmpfs "$mudbox_path"
    end
    for mudbox_path in $mudbox_blocked_files
        if test -e "$mudbox_path"
            # Bubblewrap cannot mount over symlink destinations.
            set -l mudbox_target (command realpath -e -- "$mudbox_path")
            if test $status -ne 0
                printf 'mudbox.nossh: could not resolve blocked path: %s\n' "$mudbox_path" >&2
                return 1
            end
            set --append mudbox_mounts --ro-bind /dev/null "$mudbox_target"
        end
    end

    command env -u LD_PRELOAD -u SSH_AUTH_SOCK bwrap \
        --unshare-user --unshare-pid \
        --proc /proc \
        --die-with-parent \
        $mudbox_mounts \
        --dev /dev \
        $mudbox_env \
        --chdir "$mudbox_workdir" \
        -- $argv
end
