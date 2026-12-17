function sandbox --description 'Run a command with network, writable CWD, and a temporary home'
    # Do not let a host preload leak into helper processes before bwrap clears the environment.
    set -lx LD_PRELOAD
    argparse --ignore-unknown all-env -- $argv
    or return
    set -l sandbox_forward_all_env false
    if set -q _flag_all_env
        set sandbox_forward_all_env true
    end

    set -l workdir (command realpath -e -- "$PWD")
    if test $status -ne 0
        printf 'sandbox: current directory does not exist: %s\n' "$PWD" >&2
        return 1
    end

    set -l sandbox_workdir_repo_root (command git -C "$workdir" rev-parse --show-toplevel 2>/dev/null)
    if test $status -eq 0
        set sandbox_workdir_repo_root (command realpath -e -- "$sandbox_workdir_repo_root")
        if test $status -ne 0
            set sandbox_workdir_repo_root
        end
    end

    set -l sandbox_command
    if set -q argv[1]; and test -n "$argv[1]"; and not string match -q -- '-*' "$argv[1]"
        set sandbox_command (command basename -- "$argv[1]")
        if not string match -qr '^[A-Za-z0-9_][A-Za-z0-9._+-]*$' -- "$sandbox_command"
            set sandbox_command
        end
    end
    set -l sandbox_command_path
    if set -q argv[1]; and test -n "$argv[1]"; and not string match -q -- '-*' "$argv[1]"
        set sandbox_command_path (command realpath -e -- (command -v -- "$argv[1]" 2>/dev/null))
        if test $status -ne 0
            set sandbox_command_path
        end
    end
    set -l sandbox_is_wine_command false
    if string match -q 'wine*' -- "$sandbox_command"; or test "$sandbox_command" = winetricks
        set sandbox_is_wine_command true
    end

    set -l sandbox_mounts
    set -l sandbox_home /home/xk
    # Keep one host Wine prefix available at the sandbox's normal prefix path.
    set -l wine_prefix_host
    set -l wine_prefix_requested false
    if set -q WINEPREFIX[1]; and test -n "$WINEPREFIX[1]"
        set wine_prefix_host $WINEPREFIX[1]
        set wine_prefix_requested true
    else if test "$sandbox_is_wine_command" = true; and test -d "$HOME/.wine"
        set wine_prefix_host "$HOME/.wine"
    end
    set -l wine_prefix_mount "$sandbox_home/.wine"
    if test -n "$wine_prefix_host"
        set wine_prefix_host (command realpath -e -- "$wine_prefix_host")
        if test $status -ne 0; or not test -d "$wine_prefix_host"
            if test "$wine_prefix_requested" = true
                printf 'sandbox: WINEPREFIX does not exist or is not a directory: %s\n' "$WINEPREFIX" >&2
                return 1
            end
            set wine_prefix_host
        end
    end

    set -l sandbox_shell /bin/sh
    if set -q SHELL[1]
        set sandbox_shell $SHELL[1]
    end

    set -l sandbox_term xterm-256color
    if set -q TERM[1]; and test -n "$TERM[1]"
        set sandbox_term $TERM[1]
    end

    set -l sandbox_repo_sources
    set -l sandbox_repo_targets
    set -l sandbox_repo_roots
    set -l sandbox_home_real (command realpath -e -- "$HOME")
    set -l sandbox_xdg_config_home "$HOME/.config"
    set -l sandbox_xdg_data_home "$HOME/.local/share"
    set -l sandbox_xdg_state_home "$HOME/.local/state"
    set -l sandbox_xdg_cache_home "$HOME/.cache"
    if set -q XDG_CONFIG_HOME[1]; and string match -q -- '/*' "$XDG_CONFIG_HOME[1]"
        set sandbox_xdg_config_home "$XDG_CONFIG_HOME[1]"
    end
    if set -q XDG_DATA_HOME[1]; and string match -q -- '/*' "$XDG_DATA_HOME[1]"
        set sandbox_xdg_data_home "$XDG_DATA_HOME[1]"
    end
    if set -q XDG_STATE_HOME[1]; and string match -q -- '/*' "$XDG_STATE_HOME[1]"
        set sandbox_xdg_state_home "$XDG_STATE_HOME[1]"
    end
    if set -q XDG_CACHE_HOME[1]; and string match -q -- '/*' "$XDG_CACHE_HOME[1]"
        set sandbox_xdg_cache_home "$XDG_CACHE_HOME[1]"
    end
    set -l sandbox_xdg_host_dirs \
        "$sandbox_xdg_config_home" \
        "$sandbox_xdg_data_home" \
        "$sandbox_xdg_state_home" \
        "$sandbox_xdg_cache_home"
    set -l sandbox_xdg_target_dirs
    for sandbox_xdg_host_dir in $sandbox_xdg_host_dirs
        set -l sandbox_xdg_target_dir "$sandbox_xdg_host_dir"
        if test "$sandbox_xdg_host_dir" = "$sandbox_home_real"
            set sandbox_xdg_target_dir "$sandbox_home"
        else if string match -q -- "$sandbox_home_real/"'*' "$sandbox_xdg_host_dir"
            set sandbox_xdg_target_dir "$sandbox_home/"(string replace -- "$sandbox_home_real/" '' "$sandbox_xdg_host_dir")
        end
        set --append sandbox_xdg_target_dirs "$sandbox_xdg_target_dir"
    end
    set -l sandbox_home_worktree_active false
    set -l sandbox_home_worktree_source
    set -l sandbox_home_worktree_target
    set -l sandbox_home_worktree_parent
    set -l sandbox_home_worktree_branch
    set -l sandbox_home_worktree_base
    set -l sandbox_home_worktree_git_file
    set -l sandbox_home_git_common_dir
    set -l sandbox_home_git_common_target
    set -l sandbox_home_repo_root (command git -C "$HOME" rev-parse --show-toplevel 2>/dev/null)
    if test $status -eq 0
        set -l sandbox_home_repo_real (command realpath -e -- "$sandbox_home_repo_root")
        if test "$sandbox_home_repo_real" = "$sandbox_home_real"
            set sandbox_home_git_common_dir (command git -C "$sandbox_home_real" rev-parse --git-common-dir 2>/dev/null)
            if test $status -ne 0
                printf 'sandbox: could not locate the Git metadata directory\n' >&2
                return 1
            end
            if not string match -q -- '/*' "$sandbox_home_git_common_dir"
                set sandbox_home_git_common_dir "$sandbox_home_real/$sandbox_home_git_common_dir"
            end
            set sandbox_home_git_common_dir (command realpath -e -- "$sandbox_home_git_common_dir")
            if test $status -ne 0; or not string match -q -- "$sandbox_home_real/"'*' "$sandbox_home_git_common_dir"
                printf 'sandbox: Git metadata directory must be inside HOME: %s\n' "$sandbox_home_git_common_dir" >&2
                return 1
            end

            set sandbox_home_worktree_parent (command mktemp -d "$HOME/.cache/sandbox-worktree.XXXXXX")
            if test $status -ne 0
                printf 'sandbox: could not create a temporary worktree directory\n' >&2
                return 1
            end
            set sandbox_home_worktree_source "$sandbox_home_worktree_parent/worktree"
            # Keep stable absolute paths while Git uses the temporary worktree.
            set sandbox_home_worktree_target "$sandbox_home"
            set sandbox_home_worktree_branch "sandbox/"(command basename -- "$sandbox_home_worktree_parent")
            set sandbox_home_git_common_target "/tmp/sandbox-git/"(command basename -- "$sandbox_home_worktree_parent")
            set sandbox_home_worktree_base (command git -C "$sandbox_home_real" rev-parse HEAD 2>/dev/null)
            if test $status -ne 0
                command rmdir "$sandbox_home_worktree_parent"
                printf 'sandbox: could not determine the temporary worktree base commit\n' >&2
                return 1
            end
            command git -C "$sandbox_home_real" worktree add -b "$sandbox_home_worktree_branch" "$sandbox_home_worktree_source" HEAD >/dev/null
            if test $status -ne 0
                command rmdir "$sandbox_home_worktree_parent"
                command git -C "$sandbox_home_real" branch -d -- "$sandbox_home_worktree_branch" >/dev/null 2>&1
                printf 'sandbox: could not create worktree branch %s\n' "$sandbox_home_worktree_branch" >&2
                return 1
            end
            set -l sandbox_home_worktree_git_dir (command git -C "$sandbox_home_worktree_source" rev-parse --git-dir 2>/dev/null)
            if test $status -ne 0
                command git -C "$sandbox_home_real" worktree remove --force "$sandbox_home_worktree_source" >/dev/null
                command rmdir "$sandbox_home_worktree_parent"
                command git -C "$sandbox_home_real" branch -d -- "$sandbox_home_worktree_branch" >/dev/null 2>&1
                printf 'sandbox: could not locate temporary worktree metadata\n' >&2
                return 1
            end
            if not string match -q -- '/*' "$sandbox_home_worktree_git_dir"
                set sandbox_home_worktree_git_dir "$sandbox_home_worktree_source/$sandbox_home_worktree_git_dir"
            end
            set sandbox_home_worktree_git_dir (command realpath -e -- "$sandbox_home_worktree_git_dir")
            if test $status -ne 0; or not string match -q -- "$sandbox_home_git_common_dir/"'*' "$sandbox_home_worktree_git_dir"
                command git -C "$sandbox_home_real" worktree remove --force "$sandbox_home_worktree_source" >/dev/null
                command rmdir "$sandbox_home_worktree_parent"
                command git -C "$sandbox_home_real" branch -d -- "$sandbox_home_worktree_branch" >/dev/null 2>&1
                printf 'sandbox: temporary worktree metadata is outside the Git metadata directory\n' >&2
                return 1
            end
            set sandbox_home_worktree_git_file (command mktemp "$sandbox_home_worktree_parent/gitfile.XXXXXX")
            if test $status -ne 0
                command git -C "$sandbox_home_real" worktree remove --force "$sandbox_home_worktree_source" >/dev/null
                command rmdir "$sandbox_home_worktree_parent"
                command git -C "$sandbox_home_real" branch -d -- "$sandbox_home_worktree_branch" >/dev/null 2>&1
                printf 'sandbox: could not create temporary Git metadata file\n' >&2
                return 1
            end
            printf 'gitdir: %s/%s\n' \
                "$sandbox_home_git_common_target" \
                (string replace -- "$sandbox_home_git_common_dir/" '' "$sandbox_home_worktree_git_dir") \
                > "$sandbox_home_worktree_git_file"
            set sandbox_home_worktree_active true
            set --append sandbox_repo_sources "$sandbox_home_worktree_source"
            set --append sandbox_repo_targets "$sandbox_home_worktree_target"
            set --append sandbox_repo_roots "$sandbox_home_worktree_source"
        else
            set --append sandbox_repo_sources "$HOME"
            set --append sandbox_repo_targets "$sandbox_home"
            set --append sandbox_repo_roots "$sandbox_home_repo_root"
        end
    end
    if test "$sandbox_home_worktree_active" = false; and test -d "$HOME/j"
        set -l sandbox_j_real (command realpath -e -- "$HOME/j")
        set -l sandbox_j_repo_root (command git -C "$HOME/j" rev-parse --show-toplevel 2>/dev/null)
        if test $status -eq 0
            set -l sandbox_j_repo_real (command realpath -e -- "$sandbox_j_repo_root")
            if test "$sandbox_j_repo_real" = "$sandbox_j_real"
                set --append sandbox_repo_sources "$HOME/j"
                set --append sandbox_repo_targets "$sandbox_home/j"
                set --append sandbox_repo_roots "$sandbox_j_repo_root"
            end
        end
    end

    if test "$sandbox_home_worktree_active" = true
        set -l sandbox_home_worktree_parent_target (path dirname -- "$sandbox_home_worktree_target")
        set --append sandbox_mounts --dir "$sandbox_home_worktree_parent_target"
        set --append sandbox_mounts --dir (path dirname -- "$sandbox_home_git_common_target")
        set --append sandbox_mounts --dir "$sandbox_home_git_common_target"
        set --append sandbox_mounts --bind "$sandbox_home_git_common_dir" "$sandbox_home_git_common_target"

        if test -f "$sandbox_home_worktree_source/.gitconfig"
            set --append sandbox_mounts --ro-bind \
                "$sandbox_home_worktree_source/.gitconfig" \
                "$sandbox_home/.gitconfig"
        end
        if test -f "$sandbox_home_worktree_source/.config/git/config"
            set --append sandbox_mounts --dir "$sandbox_home/.config"
            set --append sandbox_mounts --dir "$sandbox_home/.config/git"
            set --append sandbox_mounts --ro-bind \
                "$sandbox_home_worktree_source/.config/git/config" \
                "$sandbox_home/.config/git/config"
        end
    end

    # Keep nested worktrees writable while masking their ignored paths.
    set -l sandbox_repo_index 1
    while test $sandbox_repo_index -le (count $sandbox_repo_sources)
        set -l sandbox_repo_source $sandbox_repo_sources[$sandbox_repo_index]
        set -l sandbox_repo_target $sandbox_repo_targets[$sandbox_repo_index]
        set -l sandbox_repo_root $sandbox_repo_roots[$sandbox_repo_index]
        set -l sandbox_repo_source_real (command realpath -e -- "$sandbox_repo_source")
        set -l sandbox_repo_root_real (command realpath -e -- "$sandbox_repo_root")
        set -l sandbox_repo_prefix "$sandbox_repo_target"
        if test "$sandbox_repo_root_real" != "$sandbox_repo_source_real"
            set sandbox_repo_prefix "$sandbox_repo_target/"(string replace -- "$sandbox_repo_source_real/" '' "$sandbox_repo_root_real")
        end

        set --append sandbox_mounts --bind "$sandbox_repo_source" "$sandbox_repo_target"
        for sandbox_ignored_path in (command git -C "$sandbox_repo_root_real" ls-files --others --ignored --exclude-standard --directory)
            set -l sandbox_ignored_relative (string trim --right --chars=/ -- "$sandbox_ignored_path")
            set -l sandbox_ignored_target "$sandbox_repo_prefix/$sandbox_ignored_relative"
            # Keep the command being launched available even when Git ignores it.
            if test -n "$sandbox_command_path"; and test "$sandbox_repo_root_real/$sandbox_ignored_relative" = "$sandbox_command_path"
                continue
            else if string match -q -- '*/' "$sandbox_ignored_path"
                set --append sandbox_mounts --tmpfs "$sandbox_ignored_target"
            else if test -L "$sandbox_repo_root_real/$sandbox_ignored_relative"
                # Bubblewrap cannot mount over a symlink; mask its ignored target instead.
                continue
            else
                set --append sandbox_mounts --ro-bind /dev/null "$sandbox_ignored_target"
            end
        end
        set sandbox_repo_index (math $sandbox_repo_index + 1)
    end

    # An independent repository nested under HOME is absent from HOME's
    # temporary worktree and may be masked by its ignored-path mounts.
    if test "$sandbox_home_worktree_active" = true
        if test -n "$sandbox_workdir_repo_root"
            and test "$sandbox_workdir_repo_root" != "$sandbox_home_real"
            and string match -q -- "$sandbox_home_real/"'*' "$sandbox_workdir_repo_root"
            set -l sandbox_current_repo_relative (string replace -- "$sandbox_home_real/" '' "$sandbox_workdir_repo_root")
            set -l sandbox_current_repo_target "$sandbox_home_worktree_target"
            for sandbox_current_repo_component in (string split / -- "$sandbox_current_repo_relative")
                set sandbox_current_repo_target "$sandbox_current_repo_target/$sandbox_current_repo_component"
                set --append sandbox_mounts --dir "$sandbox_current_repo_target"
            end
            set --append sandbox_mounts --bind \
                "$sandbox_workdir_repo_root" \
                "$sandbox_current_repo_target"
        end
    end

    if test -n "$sandbox_command"
        set -l sandbox_state_apps $sandbox_command
        if test "$sandbox_command" = opencode
            # OpenCode's browse MCP server shares relay state with the host browser.
            set --append sandbox_state_apps browse
        end
        set -l sandbox_xdg_index 1
        while test $sandbox_xdg_index -le (count $sandbox_xdg_host_dirs)
            for sandbox_app in $sandbox_state_apps
                set -l sandbox_xdg_source "$sandbox_xdg_host_dirs[$sandbox_xdg_index]/$sandbox_app"
                if test -d "$sandbox_xdg_source"
                    set -l sandbox_xdg_target "$sandbox_xdg_target_dirs[$sandbox_xdg_index]/$sandbox_app"
                    set --append sandbox_mounts --dir (path dirname -- "$sandbox_xdg_target")
                    set --append sandbox_mounts \
                        --bind "$sandbox_xdg_source" \
                        "$sandbox_xdg_target"
                end
            end
            set sandbox_xdg_index (math $sandbox_xdg_index + 1)
        end
    end

    if test -n "$sandbox_command_path"; and string match -q -- "$sandbox_home_real/"'*' "$sandbox_command_path"
        # Add this after repository mounts so the worktree cannot hide it.
        set -l sandbox_command_target "$sandbox_home/"(string replace -- "$sandbox_home_real/" '' "$sandbox_command_path")
        set --append sandbox_mounts --dir (path dirname -- "$sandbox_command_target")
        set --append sandbox_mounts --ro-bind "$sandbox_command_path" "$sandbox_command_target"
    end

    if test "$sandbox_home_worktree_active" = true
        set --append sandbox_mounts --bind \
            "$sandbox_home_worktree_git_file" \
            "$sandbox_home_worktree_target/.git"
    end

    if test "$sandbox_home_worktree_active" = false; and not contains -- "$HOME" $sandbox_repo_sources
        if test -d "$HOME/.config"
            set --append sandbox_mounts --bind "$HOME/.config" "$sandbox_home/.config"
        end
        if test -d "$HOME/bin"
            set --append sandbox_mounts --bind "$HOME/bin" "$sandbox_home/bin"
        end
        if test -d "$HOME/.local/bin"
            set --append sandbox_mounts --ro-bind "$HOME/.local/bin" "$sandbox_home/.local/bin"
        end
        if test -d "$HOME/.local/share/cargo"
            set --append sandbox_mounts --ro-bind "$HOME/.local/share/cargo" "$sandbox_home/.local/share/cargo"
        end
        if test -d "$HOME/.local/share/uv"
            set --append sandbox_mounts --ro-bind "$HOME/.local/share/uv" "$sandbox_home/.local/share/uv"
        end
        if test -d "$HOME/.github"
            set --append sandbox_mounts --bind "$HOME/.github" "$sandbox_home/.github"
        end
        if test -d "$HOME/j"
            set --append sandbox_mounts --ro-bind "$HOME/j" "$sandbox_home/j"
        end
    end

    if test -n "$wine_prefix_host"
        set --append sandbox_mounts --bind "$wine_prefix_host" "$wine_prefix_mount"
    end

    set -l sandbox_cwd /work
    set -l home_dir (command realpath -e -- "$HOME")
    if test $status -ne 0
        printf 'sandbox: home directory does not exist: %s\n' "$HOME" >&2
        return 1
    end
    # Keep host absolute paths (e.g. /home/xk in agent configs) working inside.
    if string match -q '/home/*' -- "$home_dir"; and test "$home_dir" != "$sandbox_home"
        set --append sandbox_mounts --symlink "$sandbox_home" "$home_dir"
    end
    set -l sandbox_workdir_mapped false
    if test "$sandbox_home_worktree_active" = true
        if test "$workdir" = "$sandbox_home_real"
            set sandbox_cwd "$sandbox_home_worktree_target"
            set sandbox_workdir_mapped true
        else if string match -q -- "$sandbox_home_real/"'*' "$workdir"
            set sandbox_cwd "$sandbox_home_worktree_target/"(string replace -- "$sandbox_home_real/" '' "$workdir")
            set sandbox_workdir_mapped true
        end
    end
    set sandbox_repo_index 1
    while test $sandbox_repo_index -le (count $sandbox_repo_sources)
        set -l sandbox_repo_source_real (command realpath -e -- "$sandbox_repo_sources[$sandbox_repo_index]")
        if test "$workdir" = "$sandbox_repo_source_real"
            set sandbox_cwd $sandbox_repo_targets[$sandbox_repo_index]
            set sandbox_workdir_mapped true
            break
        else if string match -q -- "$sandbox_repo_source_real/"'*' "$workdir"
            set sandbox_cwd "$sandbox_repo_targets[$sandbox_repo_index]/"(string replace -- "$sandbox_repo_source_real/" '' "$workdir")
            set sandbox_workdir_mapped true
            break
        end
        set sandbox_repo_index (math $sandbox_repo_index + 1)
    end
    if test "$sandbox_workdir_mapped" = false; and test "$workdir" = "$home_dir"
        set sandbox_cwd "$sandbox_home"
    else if test "$sandbox_workdir_mapped" = false; and test "$workdir" = /
        set sandbox_cwd /
    else if test "$sandbox_workdir_mapped" = false
        set --append sandbox_mounts --bind "$workdir" /work
    end

    # Forward selected client settings by default; --all-env restores the full export.
    set -l sandbox_env
    for sandbox_env_entry in (command env)
        set -l sandbox_env_parts (string split -m 1 = -- "$sandbox_env_entry")
        if test (count $sandbox_env_parts) -ne 2
            continue
        end
        set -l sandbox_env_name $sandbox_env_parts[1]
        switch $sandbox_env_name
            case HOME PATH SHELL TERM PWD OLDPWD
                continue
            case WINEPREFIX
                if test -n "$wine_prefix_host"
                    set --append sandbox_env --setenv WINEPREFIX "$wine_prefix_mount"
                end
                continue
            case 'LD_*'
                continue
        end
        if test "$sandbox_forward_all_env" = false
            switch $sandbox_env_name
                case 'COPILOT_*' 'CODEX_*' 'GEMINI_*' 'OPENCODE_*'
                case GH_TOKEN GITHUB_TOKEN GH_ENTERPRISE_TOKEN GITHUB_ENTERPRISE_TOKEN GH_HOST GITHUB_HOST
                case 'OPENAI_*' 'ANTHROPIC_*' 'GOOGLE_*' 'AZURE_OPENAI_*'
                case 'MISTRAL_*' 'DEEPSEEK_*' 'COHERE_*' 'TOGETHER_*' 'PERPLEXITY_*' 'XAI_*'
                case 'HF_*' 'OLLAMA_*' 'AWS_*'
                case LANG LANGUAGE 'LC_*' NO_COLOR
                case XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XDG_CACHE_HOME
                case '*'
                    continue
            end
        end
        set -l sandbox_env_value $sandbox_env_parts[2]
        if test "$sandbox_env_value" = "$HOME"
            set sandbox_env_value "$sandbox_home"
        else if string match -q -- "$HOME/"'*' "$sandbox_env_value"
            set sandbox_env_value "$sandbox_home/"(string replace -- "$HOME/" '' "$sandbox_env_value")
        end
        set --append sandbox_env --setenv "$sandbox_env_name" "$sandbox_env_value"
    end

    if test "$sandbox_home_worktree_active" = true
        if test -f "$sandbox_home_worktree_source/.config/git/config"
            set --append sandbox_env --setenv GIT_CONFIG_GLOBAL "$sandbox_home_worktree_target/.config/git/config"
        else if test -f "$sandbox_home_worktree_source/.gitconfig"
            set --append sandbox_env --setenv GIT_CONFIG_GLOBAL "$sandbox_home_worktree_target/.gitconfig"
        end
    end
    if test "$sandbox_command" = copilot
        if not set -q COPILOT_GITHUB_TOKEN[1]; and not set -q GH_TOKEN[1]; and not set -q GITHUB_TOKEN[1]
            set -l sandbox_copilot_token (command gh auth token 2>/dev/null)
            if test $status -eq 0; and test -n "$sandbox_copilot_token"
                set --append sandbox_env --setenv COPILOT_GITHUB_TOKEN "$sandbox_copilot_token"
            end
        end
    end

    # --new-session drops the controlling terminal; skip it when attached to a TTY
    # so interactive shells keep job control.
    set -l sandbox_session_args --new-session
    if test -t 0; or test -t 1; or test -t 2
        set sandbox_session_args
    end

    command env -u LD_PRELOAD bwrap \
        --unshare-all --share-net $sandbox_session_args --die-with-parent \
        --cap-drop ALL --clearenv \
        --ro-bind /usr /usr \
        --ro-bind /bin /bin \
        --ro-bind /lib /lib \
        --ro-bind-try /lib64 /lib64 \
        --ro-bind-try /opt /opt \
        --ro-bind-try /run/systemd/resolve /run/systemd/resolve \
        --ro-bind-try /etc/ld.so.cache /etc/ld.so.cache \
        --ro-bind-try /etc/alternatives /etc/alternatives \
        --ro-bind /etc/resolv.conf /etc/resolv.conf \
        --ro-bind /etc/hosts /etc/hosts \
        --ro-bind /etc/nsswitch.conf /etc/nsswitch.conf \
        --ro-bind /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt \
        --setenv SSL_CERT_FILE /etc/ssl/certs/ca-certificates.crt \
        --setenv CURL_CA_BUNDLE /etc/ssl/certs/ca-certificates.crt \
        --proc /proc --dev /dev --tmpfs /tmp \
        --dir "$sandbox_home" \
        --dir "$sandbox_home/.local" \
        --dir "$sandbox_home/.local/share" \
        --dir "$sandbox_home/.local/state" \
        --dir "$sandbox_home/.cache" \
        --setenv HOME "$sandbox_home" \
        --setenv LD_PRELOAD "" \
        --setenv SHELL "$sandbox_shell" \
        --setenv TERM "$sandbox_term" \
        --setenv PATH "$sandbox_home/bin:$sandbox_home/.local/bin:/usr/local/bin:/usr/bin:/bin" \
        $sandbox_env \
        $sandbox_mounts \
        --chdir "$sandbox_cwd" \
        -- $argv
    set -l sandbox_status $status
    if test "$sandbox_home_worktree_active" = true
        command git -C "$sandbox_home_real" worktree remove --force "$sandbox_home_worktree_source" >/dev/null
        set -l sandbox_worktree_cleanup_status $status
        command unlink "$sandbox_home_worktree_git_file"
        if test $sandbox_worktree_cleanup_status -eq 0
            command rmdir "$sandbox_home_worktree_parent"
            set -l sandbox_worktree_directory_cleanup_status $status
            if test $sandbox_worktree_directory_cleanup_status -ne 0
                printf 'sandbox: could not remove temporary worktree directory: %s\n' "$sandbox_home_worktree_parent" >&2
                printf 'sandbox: retained branch %s\n' "$sandbox_home_worktree_branch" >&2
            else
                set -l sandbox_worktree_branch_tip (command git -C "$sandbox_home_real" rev-parse --verify "$sandbox_home_worktree_branch" 2>/dev/null)
                if test $status -eq 0; and test "$sandbox_worktree_branch_tip" = "$sandbox_home_worktree_base"
                    command git -C "$sandbox_home_real" branch -d -- "$sandbox_home_worktree_branch" >/dev/null 2>&1
                    if test $status -eq 0
                        printf 'sandbox: removed empty branch %s\n' "$sandbox_home_worktree_branch" >&2
                    else
                        printf 'sandbox: could not remove empty branch %s\n' "$sandbox_home_worktree_branch" >&2
                    end
                else
                    printf 'sandbox: retained branch %s\n' "$sandbox_home_worktree_branch" >&2
                end
            end
        else
            printf 'sandbox: could not remove temporary worktree: %s\n' "$sandbox_home_worktree_source" >&2
            if test $sandbox_status -eq 0
                set sandbox_status $sandbox_worktree_cleanup_status
            end
        end
    end
    return $sandbox_status
end
