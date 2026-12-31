# Fedora installs the ccache wrappers in /usr/lib64/ccache and prepends them
# from /etc/profile.d/ccache.sh, which is POSIX-only and never read by fish.
# Put them first explicitly so gcc, g++, cc, c++ and the cross compilers such
# as aarch64-linux-gnu-gcc go through ccache instead of /usr/bin.
set -l config_home "$HOME/.config"
if set -q XDG_CONFIG_HOME; and test -n "$XDG_CONFIG_HOME"
    set config_home "$XDG_CONFIG_HOME"
end
set -l path_file "$config_home/path"
if test -r "$path_file"
    set -l path_entries
    while read -l path_entry
        set path_entry (string trim -- "$path_entry")
        test -n "$path_entry"; or continue
        string match -q -- '#*' "$path_entry"; and continue
        switch "$path_entry"
            case '~/*'
                set path_entry "$HOME/"(string sub --start 3 -- "$path_entry")
        end
        contains -- "$path_entry" $PATH; or set --append path_entries "$path_entry"
    end < "$path_file"

    if test (count $path_entries) -gt 0
        set --prepend PATH $path_entries
    end
end

# Checkout tools keep their Fish completions next to the checkout.
set -l checkout_completions \
    "$HOME/github/xk/git-scripts/completions/fish" \
    "$HOME/github/xk/financial-planning/completions/fish"
for completions_dir in $checkout_completions
    if test -d "$completions_dir"
        contains -- "$completions_dir" $fish_complete_path
        or set --global --append fish_complete_path "$completions_dir"
    end
end

if test -d /usr/lib64/ccache
    set PATH (string match -v -e -- /usr/lib64/ccache $PATH)
    set --prepend PATH /usr/lib64/ccache
end

if not status --is-interactive
    return 0
end

################################################################################                  ##
################################################################################ interactive zone ##
################################################################################                  ##

# Keep the event handler here: fish only autoloads a function with --on-event
# when something else references it. The body is autoloaded, so running shells
# pick up changes to it on their own.
function fish_prompt_postexec --on-event fish_postexec
    fish_prompt_postexec_body $pipestatus
end

source ~/.config/fish/functions/ls.fish

# Wrap long lines in the Ctrl-F fzf preview.
set --global fzf_directory_opts --preview-window=wrap
set --global fzf_preview_file_cmd 'bat --style=numbers --color=always --wrap=character'
fzf_configure_bindings --directory=\cf --git_status=\cs --git_log=\cg --processes=\cp --history=ctrl-r

# fzf chooses its dark base scheme on a 256-colour terminal. Against the light
# kitty background that leaves several colours too pale, so retune them once for
# every fzf: header/footer/info/prompt text, the current-row background and its
# text, the matched substring, the spinner, the pointer, the marker and the
# label.
if not string match -q -- '*--color*' "$FZF_DEFAULT_OPTS"
    set --global --export FZF_DEFAULT_OPTS "$FZF_DEFAULT_OPTS --color=dark,header:#343434,footer:#343434,info:#4a4a4a,prompt:#00457a,bg+:#4a4a4a,fg+:#ffffff,hl:#003cb4,spinner:#00457a,pointer:#003f9f,marker:#005a00,label:#4a4a4a"
end
bind alt-r history-pager
bind --mode insert alt-r history-pager

# Pick a token (Alt-F) or a whole line (Alt-W) off the screen in kitty or tmux:
# enter inserts at the cursor, Ctrl-C copies, Ctrl-E edits a path, Esc cancels.
bind alt-f fzf.extract
bind --mode insert alt-f fzf.extract
bind alt-w fzf.extract.lines
bind --mode insert alt-w fzf.extract.lines

#if test -n "$TMUX"
#    set -gx TERM xterm-kitty
#end

if test -z "$SSH_TTY"; and test -z "$TMUX"
    bind pageup "kitty @ scroll-window 1p-"
    bind pagedown "kitty @ scroll-window 1p"
end

bind ctrl-backspace backward-kill-word
# fish asks terminals for xterm's modifyOtherKeys mode 1. In that mode
# ctrl+backspace has no distinct encoding, and tmux passes it through as
# ctrl-h (^H). autopair rebinds ^H to its backspace wrapper whenever
# fish_key_bindings is set, which happens after this file runs, so rebind it
# from the same event to run last. kitty sends DEL for the Backspace key, so
# Backspace is unaffected. tmux/tmux#5615
if set -q TMUX
    function tmux_ctrl_h_word_kill --on-variable fish_key_bindings
        set --query fish_key_bindings[1] || return
        bind ctrl-h backward-kill-word
        bind --mode insert ctrl-h backward-kill-word
    end
    tmux_ctrl_h_word_kill
end

bind ctrl-left backward-word
bind ctrl-right forward-word
bind ctrl-delete kill-word

# https://github.com/fish-shell/fish-shell/issues/10926#issuecomment-2689671305
bind alt-backspace backward-kill-token
bind alt-right nextd-or-forward-token
bind alt-left prevd-or-backward-token
bind alt-delete kill-token

bind \e, kill-selection backward-kill-token yank yank backward-delete-char

bind ctrl-y redo
bind alt-y yank
bind ctrl-u yank
bind ctrl-k kill-line
bind ctrl-l backward-kill-line

bind ctrl-t transpose-words

# Expand the command substitution or dot token at the cursor, turning
# `echo (pwd)` into `echo /home/xk` and `cd .` into `cd ~/github/`. With
# nothing to expand, keep ctrl-space's default of inserting a space without
# expanding an abbreviation.
bind ctrl-space 'cmdsub.expand; or path.expand; or test -n "$(commandline)" && commandline -i " "'
bind --mode insert ctrl-space 'cmdsub.expand; or path.expand; or test -n "$(commandline)" && commandline -i " "'

function cmd_to_clipboard
    commandline | head -c -1 | cb
end
bind \e\[99\;6u cmd_to_clipboard

function insert_newline
    commandline --insert \n
end
bind --mode default \e\[13\;2u insert_newline
bind --mode insert \e\[13\;2u insert_newline

function insert_previous_command
    commandline --insert -- (history -1)
end
bind \e/ insert_previous_command

source $__fish_config_dir/abbreviations

function multicd
    echo (string repeat -n (math (string length -- $argv[1]) - 1) ../)
end
abbr --add dotdot --regex '^\.\.+$' --function multicd

function last_history_item; echo $history[1]; end
abbr -a !! --position anywhere --function last_history_item

abbr -a --set-cursor=! -- for for\ s\ in\ \*\n!\ \$s\nend

function _abbr_zip
    echo zip -qr (datestamp).zip
end
abbr -a zip --function _abbr_zip

function _abbr_cbargs
    echo echo (cb | string join ' ' | string replace '⏎' '') \| string split "' '"
end
abbr -a cbargs --function _abbr_cbargs

function _abbr_parallel
    echo until.slowly parallel --eta --joblog ~/.jobs/joblog_(date +%Y-%m-%dT%H%M%S).log --shuf --resume-failed --timeout 8000%
end
abbr -a parallel --function _abbr_parallel

abbr_random_line wtv ~/watch
abbr_random_line ltv ~/listen
abbr_random_line links ~/links

function _abbr_ltc
    echo 'cr; lt -c '(lt.device)
end
abbr -a ltc --function _abbr_ltc

abbr 4DIRS --set-cursor=! "$(string join \n -- 'for dir in */' 'cd $dir' '!' 'cd ..' 'end')"

# fish 4 embeds its stock functions, so zoxide 0.9.8 can no longer read
# $__fish_data_dir/functions/cd.fish from `zoxide init fish`. Seed the copy it
# expects from the embedded definition. zoxide >= 0.10.0 does this itself.
if not functions -q __zoxide_cd_internal
    if status list-files functions/cd.fish &>/dev/null
        status get-file functions/cd.fish | string replace --regex -- '^function cd\s' 'function __zoxide_cd_internal ' | source
    else
        string replace --regex -- '^function cd\s' 'function __zoxide_cd_internal ' <$__fish_data_dir/functions/cd.fish | source
    end
end
zoxide init fish | source
# Add the worktree fallback used by `z <repo> <branch>`.
source $__fish_config_dir/functions/z.fish

set fish_color_host_remote (~/bin/str_rgb $hostname)
