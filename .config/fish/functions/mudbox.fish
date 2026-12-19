function mudbox --description 'Run a command with sensitive files hidden and SSH access'
    # Do not let a host preload access files before unshare creates the namespace.
    set -lx LD_PRELOAD

    if test (count $argv) -eq 0
        printf 'mudbox: command required\n' >&2
        return 2
    end
    if not command -q unshare
        printf 'mudbox: unshare is required\n' >&2
        return 1
    end
    if not command -q setpriv
        printf 'mudbox: setpriv is required\n' >&2
        return 1
    end

    set -l mudbox_home (command realpath -e -- "$HOME")
    if test $status -ne 0
        printf 'mudbox: home directory does not exist: %s\n' "$HOME" >&2
        return 1
    end
    set -l mudbox_workdir (command realpath -e -- "$PWD")
    if test $status -ne 0
        printf 'mudbox: current directory does not exist: %s\n' "$PWD" >&2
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

    set -l mudbox_blocked_dirs
    for mudbox_path in \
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
                printf 'mudbox: could not resolve blocked path: %s\n' "$mudbox_path" >&2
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

# Host root is unmapped in this user namespace, so root-owned SSH config
# files appear to belong to nobody. Give SSH a namespace-owned copy instead.
mudbox_ssh_stage=
mudbox_cleanup() {
    if [ -n "$mudbox_ssh_stage" ]; then
        umount /etc/ssh/ssh_config 2>/dev/null || :
        umount /etc/ssh/ssh_config.d 2>/dev/null || :
        rm -rf -- "$mudbox_ssh_stage"
    fi
}
trap mudbox_cleanup EXIT

if [ -f /etc/ssh/ssh_config ] && [ -d /etc/ssh/ssh_config.d ]; then
    mudbox_ssh_stage=$(mktemp -d "${TMPDIR:-/tmp}/mudbox-ssh.XXXXXX")
    mkdir "$mudbox_ssh_stage/ssh_config.d"
    cp /etc/ssh/ssh_config "$mudbox_ssh_stage/ssh_config"
    for mudbox_ssh_fragment in /etc/ssh/ssh_config.d/*.conf; do
        if [ -f "$mudbox_ssh_fragment" ]; then
            mudbox_ssh_name=${mudbox_ssh_fragment##*/}
            cp "$mudbox_ssh_fragment" "$mudbox_ssh_stage/ssh_config.d/$mudbox_ssh_name"
        fi
    done
    if [ -f /etc/crypto-policies/back-ends/openssh.config ]; then
        cp /etc/crypto-policies/back-ends/openssh.config "$mudbox_ssh_stage/openssh.config"
        for mudbox_ssh_fragment in "$mudbox_ssh_stage"/ssh_config.d/*.conf; do
            if [ -f "$mudbox_ssh_fragment" ]; then
                sed -i "s|Include /etc/crypto-policies/back-ends/openssh.config|Include $mudbox_ssh_stage/openssh.config|" "$mudbox_ssh_fragment"
            fi
        done
    fi
    chmod 755 "$mudbox_ssh_stage" "$mudbox_ssh_stage/ssh_config.d"
    chmod 644 "$mudbox_ssh_stage/ssh_config"
    if [ -f "$mudbox_ssh_stage/openssh.config" ]; then
        chmod 644 "$mudbox_ssh_stage/openssh.config"
    fi
    for mudbox_ssh_fragment in "$mudbox_ssh_stage"/ssh_config.d/*.conf; do
        if [ -f "$mudbox_ssh_fragment" ]; then
            chmod 644 "$mudbox_ssh_fragment"
        fi
    done
    mount --bind "$mudbox_ssh_stage/ssh_config" /etc/ssh/ssh_config
    mount --bind "$mudbox_ssh_stage/ssh_config.d" /etc/ssh/ssh_config.d
fi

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
    command env -u LD_PRELOAD unshare \
        --user --map-current-user --map-subids --keep-caps \
        --mount --propagation private \
        --pid --fork --mount-proc=/proc \
        --kill-child=SIGKILL \
        -- /bin/sh -c "$mudbox_setup" mudbox \
        (count $mudbox_blocked_dirs) \
        (count $mudbox_blocked_file_targets) \
        $mudbox_blocked_dirs \
        $mudbox_blocked_file_targets \
        $argv
end
