# .bashrc

# Source global definitions
if [ -f /etc/bashrc ]; then
	. /etc/bashrc
fi

# User specific aliases and functions
path_file="${XDG_CONFIG_HOME:-$HOME/.config}/path"
if [ -r "$path_file" ]; then
    path_entries=()
    while IFS= read -r path_entry || [ -n "$path_entry" ]; do
        path_entry="${path_entry#"${path_entry%%[![:space:]]*}"}"
        path_entry="${path_entry%"${path_entry##*[![:space:]]}"}"
        [ -n "$path_entry" ] || continue
        [[ "$path_entry" == \#* ]] && continue
        case "$path_entry" in
            "~/"*) path_entry="$HOME/${path_entry:2}" ;;
        esac
        path_entries+=("$path_entry")
    done < "$path_file"

    for ((i=${#path_entries[@]} - 1; i >= 0; i--)); do
        case ":$PATH:" in
            *":${path_entries[i]}:"*) ;;
            *) PATH="${path_entries[i]}:$PATH" ;;
        esac
    done
    export PATH
fi
export GOPATH="${XDG_DATA_HOME:-$HOME/.local/share}/go"
export VISUAL=nano
export EDITOR="$VISUAL"

eval "$(dircolors)"

###-tns-completion-start-###
if [ -f /home/xk/.tnsrc ]; then
    source /home/xk/.tnsrc
fi
###-tns-completion-end-###

export HISTFILE="${XDG_STATE_HOME}"/bash/history
export LESSCHARSET=utf-8
shopt -s histappend
shopt -s cmdhist
HISTCONTROL=ignoredups
export HISTIGNORE="&:ls:[bf]g:exit"

# Settings for interactive shell only inside this block
if [[ $- == *i* ]]
then
    #Prevent Ctrl+S Freezing things
    #stty -ixon

    shopt -s cdspell
    bind "set completion-ignore-case on" # note: bind used instead of sticking these in .inputrc
    bind "set bell-style none" # no bell
    bind "set show-all-if-ambiguous On" # show list automatically, without double tab

    complete -r cd
fi

. "/home/xk/.local/share/cargo/env"

if [ -d /usr/lib64/ccache ]; then
    filtered_path=
    IFS=: read -r -a existing_path_entries <<< "$PATH"
    for path_entry in "${existing_path_entries[@]}"; do
        [ "$path_entry" = /usr/lib64/ccache ] && continue
        if [ -n "$filtered_path" ]; then
            filtered_path+=:
        fi
        filtered_path+="$path_entry"
    done
    PATH="/usr/lib64/ccache:$filtered_path"
    export PATH
fi
