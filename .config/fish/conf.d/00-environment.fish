# environment.d is the single source for user environment values.
# systemd reads it for GUI apps and user services; fish reads the same
# files here so SSH, TTY and container sessions get the same values.
#
# Only import variables that are not already in the environment, so a
# systemd-provided value always wins. 50-ccache-path.conf is skipped
# because it expects shell expansion, which environment.d itself does
# not perform.

set -l config_home "$HOME/.config"
set -q XDG_CONFIG_HOME; and test -n "$XDG_CONFIG_HOME"; and set config_home $XDG_CONFIG_HOME

for env_file in $config_home/environment.d/60-xdg.conf $config_home/environment.d/70-tool-defaults.conf
    test -r $env_file; or continue

    for line in (cat $env_file)
        string match -qr '^\s*$' -- $line; and continue
        string match -qr '^\s*#' -- $line; and continue

        set -l pair (string split -m1 = -- $line)
        set -q pair[2]; or continue

        set -l key (string trim -- $pair[1])
        string match -qr '^[A-Za-z_][A-Za-z0-9_]*$' -- $key; or continue
        set -q $key; and continue

        set -gx $key (string trim -- $pair[2])
    end
end
