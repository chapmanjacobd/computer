function session.save --description 'Snapshot kitty tabs and tmux panes'
    /usr/bin/python3 ~/.config/kitty-tmux-session/session.py save $argv
end
