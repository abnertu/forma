#!/bin/sh
# Focus the next Herdr pane, or send the key to a program that uses it.
# Usage: focus.sh left|down|up|right KEY
#
# Neovim moves between its own windows first. At its edge, orbit.nvim asks Herdr
# for the next pane. fzf selects with ctrl+j and ctrl+k.
herdr=${HERDR_BIN_PATH:-herdr}
pane=$HERDR_ACTIVE_PANE_ID

# A shell widget and `git commit` run the program behind another process, so any
# foreground process counts. A headless Neovim, as in a test run, reads no keys.
if "$herdr" pane process-info --pane "$pane" | jq --exit-status '
  any(.result.process_info.foreground_processes[];
    .name == "fzf"
    or (.name | IN("nvim", "vim", "vi", "vimdiff", "view"))
      and (any(.argv[]?; IN("--headless", "-l", "-es", "-Es")) | not))
' >/dev/null 2>&1; then
  "$herdr" pane send-keys "$pane" "$2" >/dev/null 2>&1 && exit
fi

exec "$herdr" pane focus --direction "$1" --pane "$pane" >/dev/null 2>&1
