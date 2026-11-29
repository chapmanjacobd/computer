# environment.d is the single source for the XDG application paths.
# systemd reads it for GUI apps and user services; fish reads it here
# so SSH, TTY and container sessions get the same values.
#
# Only import variables that are not already in the environment, so a
# systemd-provided value always wins. This file deliberately does not
# source other environment.d files (50-ccache-path.conf expects shell
# expansion, which environment.d itself does not perform).

set -l config_home "$HOME/.config"
set -q XDG_CONFIG_HOME; and test -n "$XDG_CONFIG_HOME"; and set config_home $XDG_CONFIG_HOME
set -l env_file "$config_home/environment.d/60-xdg.conf"
test -r $env_file; or return 0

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
