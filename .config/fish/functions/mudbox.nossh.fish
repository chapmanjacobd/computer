function mudbox.nossh --description 'Run a command with sensitive files hidden, including SSH credentials'
    # Do not let a host preload access files before unshare creates the namespace.
    set -lx LD_PRELOAD

    if test (count $argv) -eq 0
        printf 'mudbox.nossh: command required\n' >&2
        return 2
    end
    if not command -q unshare
        printf 'mudbox.nossh: unshare is required\n' >&2
        return 1
    end
    if not command -q setpriv
        printf 'mudbox.nossh: setpriv is required\n' >&2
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

    set -l mudbox_command (command basename -- "$argv[1]")
    if test "$mudbox_command" = copilot; or test "$mudbox_command" = opencode
        if not set -q COPILOT_GITHUB_TOKEN[1]; and not set -q GH_TOKEN[1]; and not set -q GITHUB_TOKEN[1]
            set -l mudbox_copilot_token (command gh auth token 2>/dev/null)
            if test $status -eq 0; and test -n "$mudbox_copilot_token"
                set -lx COPILOT_GITHUB_TOKEN "$mudbox_copilot_token"
            end
        end
    end

    # The sandbox has its own PID namespace, so systemd cannot manage the
    # container cgroups. Use cgroupfs for podman inside the sandbox.
    set -lx CONTAINERS_CONF_OVERRIDE "$mudbox_home/.config/fish/mudbox-containers.conf"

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

    set -l mudbox_blocked_file_targets
    for mudbox_path in $mudbox_blocked_files
        if test -e "$mudbox_path"
            # Resolve symlinks so the mount masks the real destination.
            set -l mudbox_target (command realpath -e -- "$mudbox_path")
            if test $status -ne 0
                printf 'mudbox.nossh: could not resolve blocked path: %s\n' "$mudbox_path" >&2
                return 1
            end
            set --append mudbox_blocked_file_targets "$mudbox_target"
        end
    end

    # Map the subordinate IDs as well as the current user so rootless podman
    # can create nested containers. Keep only the capability needed to map
    # those IDs, so the command cannot unmount the blocked paths.
    set -l mudbox_setup '
set -eu
mudbox_ndirs=$1
mudbox_nfiles=$2
shift 2
mudbox_i=0
while [ "$mudbox_i" -lt "$mudbox_ndirs" ]; do
    mount -t tmpfs tmpfs "$1"
    shift
    mudbox_i=$((mudbox_i + 1))
done
mudbox_i=0
while [ "$mudbox_i" -lt "$mudbox_nfiles" ]; do
    mount --bind /dev/null "$1"
    shift
    mudbox_i=$((mudbox_i + 1))
done
exec setpriv \
    --bounding-set=-all,+setuid,+setgid \
    --inh-caps=-all,+setuid,+setgid \
    --ambient-caps=-all,+setuid,+setgid \
    --no-new-privs \
    -- "$@"
'

    # A separate PID namespace prevents reaching the host filesystem through
    # another process's /proc/<pid>/root.
    command env -u LD_PRELOAD -u SSH_AUTH_SOCK unshare \
        --user --map-current-user --map-subids --keep-caps \
        --mount --propagation private \
        --pid --fork --mount-proc=/proc \
        --kill-child=SIGKILL \
        -- /bin/sh -c "$mudbox_setup" mudbox.nossh \
        (count $mudbox_blocked_dirs) \
        (count $mudbox_blocked_file_targets) \
        $mudbox_blocked_dirs \
        $mudbox_blocked_file_targets \
        $argv
end
