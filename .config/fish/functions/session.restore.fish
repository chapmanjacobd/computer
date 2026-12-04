function session.restore --description 'Recreate the saved kitty tabs and tmux panes'
    /usr/bin/python3 ~/.config/kitty-tmux-session/session.py restore $argv
end
