# computer

if you wanna be my lover you gotta get with my friends:

- [cb](https://github.com/niedzielski/cb)
- [move lines of text](https://github.com/chapmanjacobd/computer/blob/main/.config/fish/functions/lines.mv.fish)
- [filter file](https://github.com/chapmanjacobd/computer/blob/main/.config/fish/functions/file.lines.filter.fish)
- [git-scripts](https://github.com/chapmanjacobd/git-scripts)
- [phone](https://github.com/chapmanjacobd/phone)

## Setup

    cd $HOME
    git clone --no-checkout https://github.com/chapmanjacobd/computer
    mv computer/.git/ .
    rmdir computer

    # do this to keep your local versions of conflicts
    git reset && git ls-files -z --deleted | xargs -0 git checkout --

    # or mi casa, su casa? sin casa (this will delete everything in your home folder)
    #git reset --hard HEAD && git clean -fd

    bash .github/setup-server.sh
    bash .github/setup-fedora.sh

## Notable tmux helpers

- [`.config/tmux/scrollback`](https://github.com/chapmanjacobd/computer/blob/main/.config/tmux/scrollback)
  opens a pane's scrollback in `less` as a floating tmux pane and adds
  prompt-aware navigation.
- [`.config/tmux/kitty-new-tab`](https://github.com/chapmanjacobd/computer/blob/main/.config/tmux/kitty-new-tab)
  opens a new kitty tab in the current tmux pane's directory.
- Related helpers live in [`.config/tmux/next-prompt-or-cancel`](https://github.com/chapmanjacobd/computer/blob/main/.config/tmux/next-prompt-or-cancel).
