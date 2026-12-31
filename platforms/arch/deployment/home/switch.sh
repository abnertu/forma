unset DRY_RUN
plan=0
for argument in "$@"; do
  case "$argument" in
    --verbose) export VERBOSE=1 ;;
    --dry-run) export DRY_RUN=1 ;;
    --plan) plan=1 ;;
    --help)
      printf 'usage: home-switch [--verbose] [--dry-run] [--plan]\n'
      exit 0
      ;;
    *)
      printf 'usage: home-switch [--verbose] [--dry-run] [--plan]\n' >&2
      exit 2
      ;;
  esac
done
# The generation profile points at the active activation package.
profile="${XDG_STATE_HOME:-$HOME/.local/state}/nix/profiles/home-manager"
active=$(readlink -f "$profile" 2>/dev/null || true)
unchanged=0
[[ $active != "$(readlink -f "$activation_package")" ]] || unchanged=1
# Print the line $2 in the style $1.
styled_line() {
  if decorated 1 "${VERBOSE:+1}"; then
    printf '\033[%sm%s\033[0m\n' "$1" "$2"
  else
    printf '%s\n' "$2"
  fi
}
if ((plan)); then
  if ((unchanged)); then
    styled_line 2 '= Home Manager generation unchanged'
  else
    styled_line 33 "~ Home Manager activates a new generation ($activation_package)"
  fi
  exit 0
fi
# The locked Home Manager activation driver 0 updates its generation profile
# at writeBoundary, after preflight. No second evaluation or target override.
unset HOME_MANAGER_BACKUP_EXT HOME_MANAGER_BACKUP_OVERWRITE SKIP_SANITY_CHECKS
# Home Manager activation requires USER; non-login shells may not set it.
export USER="${USER:-$(id -un)}"
activate=("$activation_package/activate" --driver-version 0)
if [[ -v DRY_RUN ]]; then
  exec "${activate[@]}"
elif [[ -v VERBOSE ]]; then
  "${activate[@]}"
else
  # The progress lines of Home Manager and Nix. Each other line stays visible,
  # so a warning in an unknown form is never hidden.
  routine="^(Activating "
  routine+="|Starting Home Manager activation\$"
  routine+="|Creating new profile generation\$"
  routine+="|No change so reusing latest profile generation\$"
  routine+="|Cleaning up orphan links from "
  routine+="|Creating home file links in "
  routine+="|(replacing old|installing) 'home-manager-path'\$"
  routine+="|building '/nix/store/[^']*-user-environment\.drv'\.\.\.\$)"
  # The loop runs in this shell, so that the log outlives the pipe.
  shopt -s lastpipe
  log='' status=0
  # Home Manager translates its lines. The list above holds the English ones.
  LANGUAGE=en "${activate[@]}" 2>&1 | while IFS= read -r line || [[ -n $line ]]; do
    log+=$line$'\n'
    [[ $line =~ $routine ]] || printf '%s\n' "$line"
  done || status=$?
  if ((status)); then
    heading 'Complete log of the failed Home Manager activation'
    printf '%s' "$log"
    exit "$status"
  fi
fi
if ((unchanged)); then
  styled_line 2 'Home Manager converged: generation unchanged.'
else
  styled_line 0 'Home Manager converged: new generation.'
fi
