function 22phone
    set -l excludes \
        .config/systemd \
        .config/autostart \
        '.config/kde*' \
        .config/kitty \
        .config/Code \
        .config/VSCodium \
        '.config/fish/functions/22*.fish' \
        .config/opencode/AGENTS.md \
        .config/copilot \
        .github/dnf_installed \
        .github/setup-fedora.sh \
        .github/setup-ostree.sh \
        .github/setup-server.sh \
        .github/setup-suse.sh \
        'bin/condos.toml' \
        'bin/invoice*' \
        'bin/savings*'
    set -l options
    for path in $excludes
        set -a options --exclude "$path"
    end
    set -a options $argv
    _22_copy_to "$HOME/phone" $options
end
