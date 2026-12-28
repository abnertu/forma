mode=switch
verbose_seen=0
usage() { printf 'usage: %s [--plan | --update] [--verbose]\n' "$deployment_name"; }
while (($#)); do
  argument=$1
  shift
  case "$argument" in
    --plan | --update)
      [[ $mode == switch ]] || {
        usage >&2
        exit 2
      }
      mode=${argument#--}
      ;;
    --uninstall | --forget)
      printf '%s: %s is not supported on NixOS\n' "$deployment_name" "$argument" >&2
      exit 2
      ;;
    --verbose)
      ((verbose_seen == 0)) || {
        usage >&2
        exit 2
      }
      verbose_seen=1
      ;;
    --help)
      usage
      exit 0
      ;;
    *)
      usage >&2
      exit 2
      ;;
  esac
done
# Root runs the privileged steps directly; anyone else goes through sudo.
as_root() {
  if ((EUID == 0)); then
    "$@"
  else
    sudo "$@"
  fi
}
heading_style='' heading_end=''
# The CLI styles its headings by the same rule; verbose output stays plain.
if [[ -t 2 && ${TERM:-dumb} != dumb && ! -v NO_COLOR && -z ${CI:-} ]] &&
  ((verbose_seen == 0)); then
  heading_style=$'\e[1;36m' heading_end=$'\e[0m'
fi
heading() { printf '\n%s==> %s <==%s\n\n' "$heading_style" "$1" "$heading_end" >&2; }
debug=()
stc=()
if ((verbose_seen)); then
  debug=(env STC_DEBUG=1)
  stc=(-E STC_DEBUG=1)
fi
if [[ $mode == plan ]]; then
  heading 'Plan: NixOS activation'
  as_root "${debug[@]}" "$toplevel/bin/switch-to-configuration" dry-activate
  exit 0
fi
# An update equals a switch: the lock pins every package.
heading 'Switch: NixOS activation'
as_root "$toplevel/sw/bin/nix-env" -p /nix/var/nix/profiles/system --set "$toplevel"
# As nixos-rebuild does: a transient unit survives restarts of the caller's
# session, network or SSH daemon during the switch.
status=0
as_root "$toplevel/sw/bin/systemd-run" \
  -E LOCALE_ARCHIVE -E NIXOS_INSTALL_BOOTLOADER "${stc[@]}" \
  --collect --no-ask-password --pipe --quiet --service-type=exec \
  --unit=nacre-switch-to-configuration --wait \
  "$toplevel/bin/switch-to-configuration" switch || status=$?
if ((verbose_seen)); then
  heading 'Home Manager activation'
  as_root "$toplevel/sw/bin/journalctl" --boot --no-pager --unit "nacre-home-*" --since -10min >&2 || true
fi
exit "$status"
