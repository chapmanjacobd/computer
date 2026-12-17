function sandbox --description 'Run a command with network, writable CWD, and a temporary home'
    # Do not let a host preload leak into helper processes before bwrap clears the environment.
    set -lx LD_PRELOAD
    argparse --ignore-unknown all-env -- $argv
    or return
    set -l sandbox_forward_all_env false
    if set -q _flag_all_env[1]
        set sandbox_forward_all_env true
    end

    set -l sandbox_home /home/xk
    set -l sandbox_path_dirs "$sandbox_home/bin" "$sandbox_home/.local/bin" /usr/local/bin /usr/bin /bin
    set -l sandbox_mounts
    set -l sandbox_env
    set -l sandbox_shell /bin/sh
    set -l sandbox_term xterm-256color
    set -l sandbox_xdg_config_home
    set -l sandbox_xdg_data_home
    set -l sandbox_xdg_state_home
    set -l sandbox_xdg_cache_home
    set -l sandbox_xdg_host_dirs
    set -l sandbox_xdg_target_dirs
    set -l sandbox_state_apps
    set -l sandbox_exposed_binaries
    set -l sandbox_repo_sources
    set -l sandbox_repo_targets
    set -l sandbox_masked_dir_targets
    set -l sandbox_host_dir_targets
    set -l sandbox_home_worktree_active false
    set -l sandbox_home_worktree_source
    set -l sandbox_home_worktree_target
    set -l sandbox_home_worktree_parent
    set -l sandbox_home_worktree_branch
    set -l sandbox_home_worktree_base
    set -l sandbox_home_worktree_git_file
    set -l sandbox_home_git_common_dir
    set -l sandbox_home_git_common_target
    set -l sandbox_worktree_error
    set -l sandbox_worktree_created false
    set -l sandbox_workdir_target
    set -l sandbox_command
    set -l sandbox_command_path
    set -l sandbox_command_real_path
    set -l wine_prefix_host
    set -l wine_prefix_input
    set -l wine_prefix_requested false

    set -l workdir (command realpath -e -- "$PWD")
    if test $status -ne 0
        printf 'sandbox: current directory does not exist: %s\n' "$PWD" >&2
        return 1
    end
    set -l home_real (command realpath -e -- "$HOME")
    if test $status -ne 0
        printf 'sandbox: home directory does not exist: %s\n' "$HOME" >&2
        return 1
    end

    set -l workdir_repo_root
    set -l workdir_repo_candidate (command git -C "$workdir" rev-parse --show-toplevel 2>/dev/null)
    if test $status -eq 0
        set workdir_repo_root (command realpath -e -- "$workdir_repo_candidate" 2>/dev/null)
        if test $status -ne 0
            set workdir_repo_root
        end
    end

    # Resolve the command without following a final symlink: that path is what
    # PATH lookup will open inside the sandbox.
    set -l command_lookup
    if set -q argv[1]; and test -n "$argv[1]"; and not string match -q -- '-*' "$argv[1]"
        set sandbox_command (command basename -- "$argv[1]")
        if not string match -qr '^[A-Za-z0-9_][A-Za-z0-9._+-]*$' -- "$sandbox_command"
            set sandbox_command
        end
        set command_lookup (command -v -- "$argv[1]" 2>/dev/null)
        if test $status -eq 0; and test -n "$command_lookup"
            set sandbox_command_path (command realpath -e -s -- "$command_lookup" 2>/dev/null)
            if test $status -ne 0
                set sandbox_command_path
            end
        end
        if test -n "$sandbox_command_path"
            set sandbox_command_real_path (command realpath -e -- "$sandbox_command_path" 2>/dev/null)
            if test $status -ne 0
                set sandbox_command_real_path "$sandbox_command_path"
            end
            set --append sandbox_exposed_binaries "$sandbox_command_path"
            if test "$sandbox_command_real_path" != "$sandbox_command_path"
                set --append sandbox_exposed_binaries "$sandbox_command_real_path"
            end
        end
    end

    if set -q SHELL[1]; and test -n "$SHELL[1]"
        set sandbox_shell $SHELL[1]
    end
    if set -q TERM[1]; and test -n "$TERM[1]"
        set sandbox_term $TERM[1]
    end

    # Keep one host Wine prefix available at the sandbox's normal prefix path.
    set -l sandbox_is_wine_command false
    if string match -q 'wine*' -- "$sandbox_command"; or test "$sandbox_command" = winetricks
        set sandbox_is_wine_command true
    end
    if set -q WINEPREFIX[1]; and test -n "$WINEPREFIX[1]"
        set wine_prefix_input $WINEPREFIX[1]
        set wine_prefix_host $WINEPREFIX[1]
        set wine_prefix_requested true
    else if test "$sandbox_is_wine_command" = true; and test -d "$HOME/.wine"
        set wine_prefix_host "$HOME/.wine"
    end
    if test -n "$wine_prefix_host"
        set wine_prefix_host (command realpath -e -- "$wine_prefix_host" 2>/dev/null)
        if test $status -ne 0; or not test -d "$wine_prefix_host"
            if test "$wine_prefix_requested" = true
                printf 'sandbox: WINEPREFIX does not exist or is not a directory: %s\n' "$wine_prefix_input" >&2
                return 1
            end
            set wine_prefix_host
        end
    end

    # Selected application state is shared with the host so auth and browser
    # relay state survive inside the disposable home.
    if test -n "$sandbox_command"
        set --append sandbox_state_apps "$sandbox_command"
        if test "$sandbox_command" = opencode
            set --append sandbox_state_apps browse
            # OpenCode's browse MCP binary is normally installed beside opencode.
            set -l browse_lookup (command -v -- browse 2>/dev/null)
            set -l browse_path
            if test $status -eq 0; and test -n "$browse_lookup"
                set browse_path (command realpath -e -s -- "$browse_lookup" 2>/dev/null)
                if test $status -ne 0
                    set browse_path
                end
            end
            if test -z "$browse_path"; and test -x "$home_real/.local/bin/browse"
                set browse_path "$home_real/.local/bin/browse"
            end
            if test -n "$browse_path"
                set --append sandbox_exposed_binaries "$browse_path"
                set -l browse_real (command realpath -e -- "$browse_path" 2>/dev/null)
                if test $status -eq 0; and test "$browse_real" != "$browse_path"
                    set --append sandbox_exposed_binaries "$browse_real"
                end
            end
        end
    end

    # Always expose gitleaks so git hooks work inside the sandbox even when the
    # sandboxed command is not gitleaks itself.
    set -l gitleaks_lookup (command -v -- gitleaks 2>/dev/null)
    set -l gitleaks_path
    if test $status -eq 0; and test -n "$gitleaks_lookup"
        set gitleaks_path (command realpath -e -s -- "$gitleaks_lookup" 2>/dev/null)
        if test $status -ne 0
            set gitleaks_path
        end
    end
    if test -z "$gitleaks_path"; and test -x "$home_real/.local/bin/gitleaks"
        set gitleaks_path "$home_real/.local/bin/gitleaks"
    end
    if test -n "$gitleaks_path"
        set --append sandbox_exposed_binaries "$gitleaks_path"
        set -l gitleaks_real (command realpath -e -- "$gitleaks_path" 2>/dev/null)
        if test $status -eq 0; and test "$gitleaks_real" != "$gitleaks_path"
            set --append sandbox_exposed_binaries "$gitleaks_real"
        end
        set -l gitleaks_target "$gitleaks_path"
        if string match -q -- "$home_real/"'*' "$gitleaks_path"
            set gitleaks_target "$sandbox_home/"(string replace -- "$home_real/" '' "$gitleaks_path")
        end
        set -l gitleaks_dir (command dirname -- "$gitleaks_target")
        if not contains -- "$gitleaks_dir" $sandbox_path_dirs
            set --append sandbox_path_dirs "$gitleaks_dir"
        end
    end

    set sandbox_xdg_config_home "$home_real/.config"
    set sandbox_xdg_data_home "$home_real/.local/share"
    set sandbox_xdg_state_home "$home_real/.local/state"
    set sandbox_xdg_cache_home "$home_real/.cache"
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
    set sandbox_xdg_host_dirs \
        "$sandbox_xdg_config_home" \
        "$sandbox_xdg_data_home" \
        "$sandbox_xdg_state_home" \
        "$sandbox_xdg_cache_home"
    for sandbox_xdg_dir in $sandbox_xdg_host_dirs
        set -l sandbox_xdg_target_dir "$sandbox_xdg_dir"
        if test "$sandbox_xdg_dir" = "$home_real"
            set sandbox_xdg_target_dir "$sandbox_home"
        else if string match -q -- "$home_real/"'*' "$sandbox_xdg_dir"
            set sandbox_xdg_target_dir "$sandbox_home/"(string replace -- "$home_real/" '' "$sandbox_xdg_dir")
        end
        set --append sandbox_xdg_target_dirs "$sandbox_xdg_target_dir"
    end

    # If HOME itself is a Git repository, each sandbox gets an isolated worktree
    # of HEAD at the same path. Otherwise bind HOME (or its parent worktree)
    # and mask ignored files below.
    set -l sandbox_home_repo_root (command git -C "$home_real" rev-parse --show-toplevel 2>/dev/null)
    set -l sandbox_home_repo_root_status $status
    if test $sandbox_home_repo_root_status -eq 0
        set -l sandbox_home_repo_real (command realpath -e -- "$sandbox_home_repo_root" 2>/dev/null)
        set -l sandbox_home_repo_real_status $status
        if test $sandbox_home_repo_real_status -eq 0; and test "$sandbox_home_repo_real" = "$home_real"
            set sandbox_home_git_common_dir (command git -C "$home_real" rev-parse --git-common-dir 2>/dev/null)
            if test $status -ne 0
                printf 'sandbox: could not locate the Git metadata directory\n' >&2
                return 1
            end
            if not string match -q -- '/*' "$sandbox_home_git_common_dir"
                set sandbox_home_git_common_dir "$home_real/$sandbox_home_git_common_dir"
            end
            set sandbox_home_git_common_dir (command realpath -e -- "$sandbox_home_git_common_dir" 2>/dev/null)
            if test $status -ne 0; or not string match -q -- "$home_real/"'*' "$sandbox_home_git_common_dir"
                printf 'sandbox: Git metadata directory must be inside HOME: %s\n' "$sandbox_home_git_common_dir" >&2
                return 1
            end

            command mkdir -p -- "$home_real/.cache"
            if test $status -ne 0
                printf 'sandbox: could not create cache directory for temporary worktree\n' >&2
                return 1
            end
            set sandbox_home_worktree_parent (command mktemp -d "$home_real/.cache/sandbox-worktree.XXXXXX")
            if test $status -ne 0
                printf 'sandbox: could not create a temporary worktree directory\n' >&2
                return 1
            end
            set sandbox_home_worktree_source "$sandbox_home_worktree_parent/worktree"
            # Keep stable absolute paths while Git uses the temporary worktree.
            set sandbox_home_worktree_target "$sandbox_home"
            set sandbox_home_worktree_branch "sandbox/"(command basename -- "$sandbox_home_worktree_parent")
            set sandbox_home_git_common_target "/tmp/sandbox-git/"(command basename -- "$sandbox_home_worktree_parent")
            set sandbox_home_worktree_base (command git -C "$home_real" rev-parse HEAD 2>/dev/null)
            if test $status -ne 0
                command rmdir "$sandbox_home_worktree_parent"
                printf 'sandbox: could not determine the temporary worktree base commit\n' >&2
                return 1
            end

            while true
                command git -C "$home_real" worktree add -b "$sandbox_home_worktree_branch" "$sandbox_home_worktree_source" HEAD >/dev/null 2>&1
                if test $status -ne 0
                    set sandbox_worktree_error "could not create worktree branch $sandbox_home_worktree_branch"
                    break
                end
                set sandbox_worktree_created true

                set -l sandbox_worktree_git_dir (command git -C "$sandbox_home_worktree_source" rev-parse --git-dir 2>/dev/null)
                if test $status -ne 0
                    set sandbox_worktree_error "could not locate temporary worktree metadata"
                    break
                end
                if not string match -q -- '/*' "$sandbox_worktree_git_dir"
                    set sandbox_worktree_git_dir "$sandbox_home_worktree_source/$sandbox_worktree_git_dir"
                end
                set sandbox_worktree_git_dir (command realpath -e -- "$sandbox_worktree_git_dir" 2>/dev/null)
                if test $status -ne 0; or not string match -q -- "$sandbox_home_git_common_dir/"'*' "$sandbox_worktree_git_dir"
                    set sandbox_worktree_error "temporary worktree metadata is outside the Git metadata directory"
                    break
                end

                set sandbox_home_worktree_git_file (command mktemp "$sandbox_home_worktree_parent/gitfile.XXXXXX" 2>/dev/null)
                if test $status -ne 0
                    set sandbox_home_worktree_git_file
                    set sandbox_worktree_error "could not create temporary Git metadata file"
                    break
                end
                printf 'gitdir: %s/%s\n' \
                    "$sandbox_home_git_common_target" \
                    (string replace -- "$sandbox_home_git_common_dir/" '' "$sandbox_worktree_git_dir") >"$sandbox_home_worktree_git_file"
                if test $status -ne 0
                    set sandbox_worktree_error "could not write temporary Git metadata file"
                    break
                end
                break
            end

            if test -n "$sandbox_worktree_error"
                if test "$sandbox_worktree_created" = true
                    command git -C "$home_real" worktree remove --force "$sandbox_home_worktree_source" >/dev/null 2>&1
                end
                if test -n "$sandbox_home_worktree_git_file"
                    command unlink "$sandbox_home_worktree_git_file" 2>/dev/null
                end
                command rmdir "$sandbox_home_worktree_parent" 2>/dev/null
                command git -C "$home_real" branch -d -- "$sandbox_home_worktree_branch" >/dev/null 2>&1
                printf 'sandbox: %s\n' "$sandbox_worktree_error" >&2
                return 1
            end

            set sandbox_home_worktree_active true
            set --append sandbox_repo_sources "$sandbox_home_worktree_source"
            set --append sandbox_repo_targets "$sandbox_home_worktree_target"
        else if test $sandbox_home_repo_real_status -eq 0
            set --append sandbox_repo_sources "$home_real"
            set --append sandbox_repo_targets "$sandbox_home"
        end
    end

    if test "$sandbox_home_worktree_active" = true
        set --append sandbox_mounts \
            --bind "$sandbox_home_git_common_dir" "$sandbox_home_git_common_target"
    end

    # Bind repositories and replace ignored paths with empty placeholders.
    # Later mounts (app state, CWD, binaries) can deliberately restore access.
    set -l sandbox_repo_index 1
    while test $sandbox_repo_index -le (count $sandbox_repo_sources)
        set -l sandbox_repo_source $sandbox_repo_sources[$sandbox_repo_index]
        set -l sandbox_repo_target $sandbox_repo_targets[$sandbox_repo_index]
        set --append sandbox_mounts --bind "$sandbox_repo_source" "$sandbox_repo_target"

        for sandbox_ignored_path in (command git -C "$sandbox_repo_source" ls-files --others --ignored --exclude-standard --directory 2>/dev/null)
            set -l sandbox_ignored_relative (string trim --right --chars=/ -- "$sandbox_ignored_path")
            if test -z "$sandbox_ignored_relative"
                continue
            end
            set -l sandbox_ignored_target "$sandbox_repo_target/$sandbox_ignored_relative"
            if string match -q -- '*/' "$sandbox_ignored_path"
                set --append sandbox_mounts --tmpfs "$sandbox_ignored_target"
                set --append sandbox_masked_dir_targets "$sandbox_ignored_target"
            else if test -L "$sandbox_repo_source/$sandbox_ignored_relative"
                # Bubblewrap cannot mount over a symlink; leave it alone.
                continue
            else
                set --append sandbox_mounts --ro-bind /dev/null "$sandbox_ignored_target"
            end
        end
        set sandbox_repo_index (math $sandbox_repo_index + 1)
    end

    # Keep host ~/j available; it is intentionally outside the temporary worktree.
    set --append sandbox_mounts --dir "$sandbox_home/j"
    set --append sandbox_mounts --bind "$home_real/j" "$sandbox_home/j"
    set --append sandbox_host_dir_targets "$sandbox_home/j"

    # Always expose host ~/.local/bin read-only, after ignored-path masking.
    if test -d "$home_real/.local/bin"
        set --append sandbox_mounts --ro-bind "$home_real/.local/bin" "$sandbox_home/.local/bin"
        set --append sandbox_host_dir_targets "$sandbox_home/.local/bin"
    end

    # When HOME is not backed by a repository worktree, expose the host home
    # pieces needed to run host tools while keeping the rest disposable.
    if test "$sandbox_home_worktree_active" = false; and not contains -- "$home_real" $sandbox_repo_sources
        if test -d "$home_real/.config"
            set --append sandbox_mounts --bind "$home_real/.config" "$sandbox_home/.config"
            set --append sandbox_host_dir_targets "$sandbox_home/.config"
        end
        if test -d "$home_real/bin"
            set --append sandbox_mounts --bind "$home_real/bin" "$sandbox_home/bin"
            set --append sandbox_host_dir_targets "$sandbox_home/bin"
        end
        if test -d "$home_real/.local/share/cargo"
            set --append sandbox_mounts --bind "$home_real/.local/share/cargo" "$sandbox_home/.local/share/cargo"
            set --append sandbox_host_dir_targets "$sandbox_home/.local/share/cargo"
        end
        if test -d "$home_real/.local/share/uv"
            set --append sandbox_mounts --bind "$home_real/.local/share/uv" "$sandbox_home/.local/share/uv"
            set --append sandbox_host_dir_targets "$sandbox_home/.local/share/uv"
        end
        if test -d "$home_real/.github"
            set --append sandbox_mounts --bind "$home_real/.github" "$sandbox_home/.github"
            set --append sandbox_host_dir_targets "$sandbox_home/.github"
        end
    end

    # Share selected application config/data/state/cache with the host.
    set -l sandbox_xdg_index 1
    while test $sandbox_xdg_index -le (count $sandbox_xdg_host_dirs)
        for sandbox_app in $sandbox_state_apps
            set -l sandbox_xdg_source "$sandbox_xdg_host_dirs[$sandbox_xdg_index]/$sandbox_app"
            if test -d "$sandbox_xdg_source"
                set -l sandbox_xdg_target "$sandbox_xdg_target_dirs[$sandbox_xdg_index]/$sandbox_app"
                set --append sandbox_mounts --bind "$sandbox_xdg_source" "$sandbox_xdg_target"
                set --append sandbox_host_dir_targets "$sandbox_xdg_target"
            end
        end
        set sandbox_xdg_index (math $sandbox_xdg_index + 1)
    end

    # CWD is always writable. Map it into the sandbox home when it lives under
    # HOME; otherwise use /work. Independent nested repositories get a writable
    # bind at their real location, and a temporary-home checkout that lacks the
    # directory falls back to binding the host directory there.
    if test "$workdir" = "$home_real"
        set sandbox_workdir_target "$sandbox_home"
    else if string match -q -- "$home_real/"'*' "$workdir"
        set -l workdir_relative (string replace -- "$home_real/" '' "$workdir")
        set sandbox_workdir_target "$sandbox_home/$workdir_relative"
        set -l nested_repo_root
        if test -n "$workdir_repo_root"
            and test "$workdir_repo_root" != "$home_real"
            and string match -q -- "$home_real/"'*' "$workdir_repo_root"
            set nested_repo_root "$workdir_repo_root"
        end
        if test -n "$nested_repo_root"
            set -l nested_repo_relative (string replace -- "$home_real/" '' "$nested_repo_root")
            set --append sandbox_mounts \
                --bind "$nested_repo_root" \
                "$sandbox_home/$nested_repo_relative"
            set --append sandbox_host_dir_targets "$sandbox_home/$nested_repo_relative"
        else if test "$sandbox_home_worktree_active" = true
            if not test -e "$sandbox_home_worktree_source/$workdir_relative"
                set --append sandbox_mounts --bind "$workdir" "$sandbox_workdir_target"
                set --append sandbox_host_dir_targets "$sandbox_workdir_target"
            end
        else
            set --append sandbox_mounts --bind "$workdir" "$sandbox_workdir_target"
            set --append sandbox_host_dir_targets "$sandbox_workdir_target"
        end
    else if test "$workdir" = /
        set sandbox_workdir_target /
    else
        set --append sandbox_mounts --bind "$workdir" /work
        set sandbox_workdir_target /work
    end

    # Make command and companion binaries available even when they are in an
    # ignored directory of HOME (for example ~/.local/bin/browse).
    set -l sandbox_mounted_binaries
    for sandbox_binary_source in $sandbox_exposed_binaries
        if not test -f "$sandbox_binary_source"
            continue
        end
        set -l sandbox_binary_target "$sandbox_binary_source"
        set -l sandbox_binary_lower
        if string match -q -- "$home_real/"'*' "$sandbox_binary_source"
            set -l sandbox_binary_relative (string replace -- "$home_real/" '' "$sandbox_binary_source")
            set sandbox_binary_target "$sandbox_home/$sandbox_binary_relative"
            if test "$sandbox_home_worktree_active" = true
                set sandbox_binary_lower "$sandbox_home_worktree_source/$sandbox_binary_relative"
            else
                set sandbox_binary_lower "$sandbox_binary_source"
            end
        end
        if contains -- "$sandbox_binary_target" $sandbox_mounted_binaries
            continue
        end
        if string match -q -r '^/(usr|bin|lib|lib64|opt)(/|$)' -- "$sandbox_binary_source"
            continue
        end
        # Bubblewrap cannot bind over a symlink destination. If the lower tree
        # already exposes this symlink, keep it and mount the resolved target.
        set -l sandbox_binary_symlink_present false
        if test -L "$sandbox_binary_source"; and test -n "$sandbox_binary_lower"
            for sandbox_host_dir_target in $sandbox_host_dir_targets
                if test "$sandbox_binary_target" = "$sandbox_host_dir_target"
                    or string match -q -- "$sandbox_host_dir_target/"'*' "$sandbox_binary_target"
                    set sandbox_binary_symlink_present true
                    break
                end
            end
            if test "$sandbox_binary_symlink_present" = false
                if test "$sandbox_home_worktree_active" = true
                    if test -L "$sandbox_binary_lower"
                        set sandbox_binary_symlink_present true
                    end
                else if contains -- "$home_real" $sandbox_repo_sources
                    set sandbox_binary_masked false
                    for sandbox_masked_dir_target in $sandbox_masked_dir_targets
                        if test "$sandbox_binary_target" = "$sandbox_masked_dir_target"
                            or string match -q -- "$sandbox_masked_dir_target/"'*' "$sandbox_binary_target"
                            set sandbox_binary_masked true
                            break
                        end
                    end
                    if test "$sandbox_binary_masked" = false
                        set sandbox_binary_symlink_present true
                    end
                end
            end
        end
        if test "$sandbox_binary_symlink_present" = true
            set --append sandbox_mounted_binaries "$sandbox_binary_target"
            continue
        end
        set --append sandbox_mounted_binaries "$sandbox_binary_target"
        set --append sandbox_mounts --ro-bind "$sandbox_binary_source" "$sandbox_binary_target"
    end

    if test "$sandbox_home_worktree_active" = true
        set --append sandbox_mounts \
            --bind "$sandbox_home_worktree_git_file" \
            "$sandbox_home_worktree_target/.git"
    end

    if test -n "$wine_prefix_host"
        set --append sandbox_mounts --bind "$wine_prefix_host" "$sandbox_home/.wine"
    end

    # Keep host absolute paths (e.g. /home/xk in agent configs) working inside.
    if string match -q '/home/*' -- "$home_real"; and test "$home_real" != "$sandbox_home"
        set --append sandbox_mounts --symlink "$sandbox_home" "$home_real"
    end

    # Forward selected client settings by default; --all-env restores the full export.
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
                    set --append sandbox_env --setenv WINEPREFIX "$sandbox_home/.wine"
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
        --setenv PATH (string join : -- $sandbox_path_dirs) \
        $sandbox_env \
        $sandbox_mounts \
        --chdir "$sandbox_workdir_target" \
        -- $argv
    set -l sandbox_status $status

    if test "$sandbox_home_worktree_active" = true
        command git -C "$home_real" worktree remove --force "$sandbox_home_worktree_source" >/dev/null
        set -l sandbox_worktree_cleanup_status $status
        command unlink "$sandbox_home_worktree_git_file" 2>/dev/null
        if test $sandbox_worktree_cleanup_status -ne 0
            printf 'sandbox: could not remove temporary worktree: %s\n' "$sandbox_home_worktree_source" >&2
            if test $sandbox_status -eq 0
                set sandbox_status $sandbox_worktree_cleanup_status
            end
        else
            command rmdir "$sandbox_home_worktree_parent" 2>/dev/null
            if test $status -ne 0
                printf 'sandbox: could not remove temporary worktree directory: %s\n' "$sandbox_home_worktree_parent" >&2
                printf 'sandbox: retained branch %s\n' "$sandbox_home_worktree_branch" >&2
            else
                set -l sandbox_worktree_branch_tip (command git -C "$home_real" rev-parse --verify "$sandbox_home_worktree_branch" 2>/dev/null)
                if test $status -ne 0
                    # The branch is already gone; nothing else to clean up.
                else if test "$sandbox_worktree_branch_tip" = "$sandbox_home_worktree_base"
                    command git -C "$home_real" branch -d -- "$sandbox_home_worktree_branch" >/dev/null 2>&1
                    if test $status -ne 0
                        printf 'sandbox: could not remove empty branch %s\n' "$sandbox_home_worktree_branch" >&2
                    end
                else
                    command git -C "$home_real" merge-or-rebase "$sandbox_home_worktree_branch"
                end
            end
        end
    end
    return $sandbox_status
end
