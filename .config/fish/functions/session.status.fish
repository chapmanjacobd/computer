function session.status --description 'Show the saved kitty and tmux layout'
    /usr/bin/python3 ~/.config/kitty-tmux-session/session.py status $argv
end
