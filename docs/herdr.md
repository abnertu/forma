# Herdr

The `dev` profile of an account supplies a workflow for parallel coding agents in separate Git worktrees:

| Part | Purpose |
| --- | --- |
| [Herdr](https://herdr.dev/) | Workspaces, tabs and panes for agents and editors |
| [Process Compose](https://github.com/F1bonacc1/process-compose) | Start, probe and log the services of a project |
| `pcw` from [herdr-compose](https://github.com/abnertu/herdr-compose) | One set of services and ports for each worktree |
| The `herdr-compose` plugin | Stop the services when Herdr removes a worktree |

Read the herdr-compose README to add a `process-compose.yaml` to a project and to start its services automatically.

## Configuration

Forma links `~/.config/herdr/config.toml` as a read-only file. The Herdr settings screen cannot save to it. To change it, supply your own file:

```nix
# homes/alice/home.nix
{
  xdg.configFile."herdr/config.toml".source = ./files/herdr.toml;
}
```

The theme follows the palette of the terminal.

### Keys

The prefix is `ctrl+space`. Press the prefix and then `space` to see all keys. The frequent actions also accept the second key with `ctrl` held, because an input method can take a plain letter. To send `ctrl+space` to a program, press the prefix two times.

The default trigger key of fcitx5 is also `ctrl+space`. If fcitx5 takes the prefix, set another `Hotkey/TriggerKeys` in its settings.

`ctrl+h`, `ctrl+j`, `ctrl+k` and `ctrl+l` need no prefix. They focus the next pane in that direction. These limits apply:

- Neovim and Vim get the key first. orbit.nvim moves between its windows, and focuses the next pane at its edge. Another configuration keeps the key.
- fzf gets the key, so `ctrl+j` and `ctrl+k` select an entry.
- All other programs lose these keys. For a new line in Claude Code, press `shift+enter`.
- The move takes about 5 ms. A key that you press within about 10 ms after it can still go to the old pane or window.

### Remote Control label

The sidebar row of a Claude Code agent shows the pane token `rc` after the agent name. Forma supplies no reporter for this token. Without a report, the row shows only the agent name.

To set the token, run this command in the pane, for example from the status line script of Claude Code:

```bash
herdr pane report-metadata "$HERDR_PANE_ID" --source user:claude-remote-control --token rc=/rc
```

The token stays until a report clears it or the pane closes. To clear it when Remote Control is off, replace `--token rc=/rc` with `--clear-token rc`.

## Plugin

Each activation links the plugin into the Herdr registry. Herdr owns that registry, so these limits apply:

- To disable the plugin, run `herdr plugin disable herdr-compose` while Herdr runs. Later activations keep it disabled.
- When you turn off the `dev` profile, the entry stays. Before that, run `herdr plugin unlink herdr-compose`.

## Develop herdr-compose in place

This link replaces the plugin and the `pcw` command together:

```nix
users.users.alice.development.links.".local/share/herdr-compose" = "/home/alice/src/herdr-compose";
```
