# kitty + tmux session

Snapshot the kitty tab order and each tab's tmux window or plain shell, recreate
it after a reboot, and keep the text that was being typed at each prompt.

## Commands

```fish
session.save      # snapshot now
session.restore   # recreate the saved layout (add --force to replace open tabs)
session.status    # show what is saved, including backups
```

The layout is stored in `~/.local/state/kitty-tmux-session/state.json`.
`session.restore` does nothing when this exact state was already restored in the
current boot and the open tabs still match. If the tabs match but saved prompt
text has not been pasted yet, it restores that text; it only refuses when
replacing the tabs would close work.

## Layout history

Before a save replaces a layout, the state being replaced is copied to
`~/.local/state/kitty-tmux-session/history/` when any part got smaller (fewer
kitty tabs/panes or tmux sessions/windows), or when the tmux server or one of
its sessions was replaced even though the window count is unchanged.

The five most recent layout-loss steps (a shrink or a replaced server/session)
are kept. Separately, the first layout change in each hour keeps a snapshot,
and the 24 most recent hourly snapshots are kept. An accidental `tmux kill-server`, a closed tab, or a bad restore can
therefore be undone even after the next save has run, while ordinary typing and
directory changes only create one hourly snapshot instead of rotating the
history away.

`session.status` lists the backups newest first, including each backup's
window names and pane directories. Restore one with:

```fish
session.restore --backup 1      # newest backup
session.restore --backup 2      # one older
session.restore --backup latest
```

Restoring a backup keeps the layout it replaces in the history too, so the
rollback itself can be undone. Backups contain the same prompt text, cwd, and
tmux layout as `state.json`, so the directory is mode `0700` and each file is
mode `0600`.

## Automatic behavior

- A systemd user timer runs `session.save` every 30 seconds. Enable it on a new
  machine with `timers.start` or
  `systemctl --user enable --now kitty-tmux-session-save.timer`.
- tmux hooks save shortly after a client detaches or a pane/window/session is
  killed.
- `~/.config/autostart/kitty-tmux-session-restore.desktop` runs
  `session.restore --auto` at KDE login. It recreates missing tmux sessions
  first (starting the server so its config is loaded), then starts kitty (or
  reuses a fresh single-tab kitty) and opens the saved tabs.

A snapshot that is just one kitty tab with one pane does not replace a larger
saved layout, so an early login snapshot cannot erase the layout. The same rule
is why `session.restore` may reuse a fresh single-tab kitty but will not replace
a kitty that already has a window of work in it without `--force`.

## Prompt text

Programs are not restarted. For each shell the snapshot stores either the
commandline currently being typed or the command line of the foreground
program. On restore that text is pasted into the new shell at the prompt
(bracketed paste, so it is not run).

Drafts are read from fish with `SIGUSR1`:

1. `~/.config/fish/conf.d/kitty-tmux-session.fish` binds a handler, writes
   `commandline -b` to `$XDG_RUNTIME_DIR/kitty-tmux-session/drafts/`, and
   registers its pid in `handler-$fish_pid` so only shells that installed the
   handler are signalled. Non-interactive fish (`fish -c`, scripts) inherit the
   environment but never register, so they are left alone.
2. `session.save` signals each registered fish shell in a tmux pane or kitty
   window.
3. `session.save` removes the old draft before signalling and waits for the
   handler to recreate it, so a stale draft or a coarse file timestamp cannot
   hide a current buffer.
4. Tmux restore waits up to five seconds per pane for the new shell to enable
   bracketed paste. If it does not, the saved text is left unpasted and a warning
   is shown rather than risking execution.

Before replacing a single starter tab, restore requests a fresh draft. A tab is
only considered blank if every shell responds with an empty buffer; unavailable
drafts and any current typing are left alone unless `--force` is used.

The draft directory is kept mode `0700`. A fish shell starts with an empty draft
and clears it when a command runs or the shell exits.

## Requirements and limits

- kitty must be started after `listen_on` was added to `kitty.conf`; the socket
  is `$XDG_RUNTIME_DIR/kitty-session-<pid>`. Only sockets that answer
  `kitty @ ls` are used.
- Only fish drafts are captured. A running command is stored as its argv, not
  as the original shell pipeline.
- Tabs with kitty splits are restored as one window per tab; the extra kitty
  splits are not recreated.
- Multiple kitty instances are flattened into the restored window.
- Tmux sessions that already exist are left alone; only missing ones are
  recreated. Restore recreates the saved window indices. Pane indices may be
  compacted when the saved layout had gaps (tmux inserts splits at
  `pane-base-index + 1`); pane order, cwd, and text follow the saved panes.
