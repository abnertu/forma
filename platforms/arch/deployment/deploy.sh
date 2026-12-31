arch_switch_args=()
home_switch_args=()
update_seen=0
uninstall_seen=0
plan_seen=0
verbose_seen=0
forget_seen=0
usage() { printf 'usage: %s [--plan | --update | --uninstall | --forget RECORD] [--verbose]\n' "$deployment_name"; }
while (($#)); do
  argument=$1
  shift
  case "$argument" in
    --forget)
      ((update_seen == 0 && $# > 0)) && [[ $1 != --* ]] || {
        usage >&2
        exit 2
      }
      update_seen=1
      forget_seen=1
      arch_switch_args+=(--forget "$1")
      shift
      ;;
    --update)
      ((update_seen == 0)) || {
        usage >&2
        exit 2
      }
      update_seen=1
      arch_switch_args+=(--update)
      ;;
    --uninstall)
      ((update_seen == 0)) || {
        usage >&2
        exit 2
      }
      update_seen=1
      uninstall_seen=1
      arch_switch_args+=(--uninstall)
      ;;
    --plan)
      ((update_seen == 0)) || {
        usage >&2
        exit 2
      }
      update_seen=1
      plan_seen=1
      arch_switch_args+=(--plan)
      home_switch_args+=(--plan)
      ;;
    --verbose)
      ((verbose_seen == 0)) || {
        usage >&2
        exit 2
      }
      verbose_seen=1
      arch_switch_args+=(--verbose)
      home_switch_args+=(--verbose)
      ;;
    --help)
      if (($# == 1)); then
        usage
        exit 0
      fi
      usage >&2
      exit 2
      ;;
    *)
      usage >&2
      exit 2
      ;;
  esac
done
heading_style='' heading_end=''
# The CLI styles its headings by the same rule; verbose output stays plain.
if [[ -t 2 && ${TERM:-dumb} != dumb && ! -v NO_COLOR && -z ${CI:-} ]] &&
  ((verbose_seen == 0)); then
  heading_style=$'\e[1;36m' heading_end=$'\e[0m'
fi
# Brackets mark a stage; arch-switch numbers its steps without them.
heading() { printf '\n%s%s%s\n' "$heading_style" "$1" "$heading_end" >&2; }
if ((plan_seen)); then
  heading '[1/2] Plan: Arch system'
  "$arch_switch" "${arch_switch_args[@]}"
  heading '[2/2] Plan: Home Manager'
  exec "$home_switch" "${home_switch_args[@]}"
fi
if ((uninstall_seen)); then
  heading '[1/1] Uninstall: Arch system'
  exec "$arch_switch" "${arch_switch_args[@]}"
fi
if ((forget_seen)); then
  heading '[1/1] Forget: Arch system'
  exec "$arch_switch" "${arch_switch_args[@]}"
fi
heading '[1/2] Arch system'
"$arch_switch" "${arch_switch_args[@]}"
heading '[2/2] Home Manager'
"$home_switch" "${home_switch_args[@]}"
# Register this deployment as the newest system generation, unless it is the
# current one; `forma rollback` switches back to an earlier one.
deployment=$(dirname "$(dirname "$(readlink -f "$0")")")
if [[ $(readlink -f "$system_profile" || true) != "$deployment" ]]; then
  sudo nix-env --profile "$system_profile" --set "$deployment"
fi
