# bash completion for forma. Keep the commands in step with `forma --help`;
# tests/test_completions.py checks this file against it.

_forma() {
  local cur=${COMP_WORDS[COMP_CWORD]} prev=${COMP_WORDS[COMP_CWORD - 1]}
  local commands="install plan switch upgrade uninstall forget status checkhealth packages changes generations rollback check build ai hotspot noctalia"
  local i command='' args=()
  # The command follows the global options; collect its positional arguments.
  for ((i = 1; i < COMP_CWORD; i++)); do
    case ${COMP_WORDS[i]} in
      --dir) ((i++)) ;;
      --override-input) ((i += 2)) ;;
      -*) ;;
      *) if [[ -z $command ]]; then command=${COMP_WORDS[i]}; else args+=("${COMP_WORDS[i]}"); fi ;;
    esac
  done
  local position=${#args[@]}

  if [[ $prev == --dir ]]; then
    mapfile -t COMPREPLY < <(compgen -d -- "$cur")
    return
  fi
  if [[ -z $command ]]; then
    [[ $cur == -* ]] && commands='--dir --override-input --verbose --help --version'
    mapfile -t COMPREPLY < <(compgen -W "$commands" -- "$cur")
    return
  fi

  local words=''
  case $command in
    install)
      case $prev in
        --role) words='minimal workstation runner' ;;
        --runner-config)
          compopt -o filenames
          mapfile -t COMPREPLY < <(compgen -f -- "$cur")
          return
          ;;
        --user | --hostname | --timezone | --locale | --repo | --snapshot | --forma-input) return ;;
        *) words='--user --hostname --role --runner-config --timezone --locale --repo --snapshot --yes --force --checkout-only --forma-input' ;;
      esac
      ;;
    upgrade)
      case ${args[0]:-} in
        '') words='system self aur' ;;
        self | aur) words='--yes' ;;
      esac
      ;;
    packages) ((position == 0)) && words='--json' ;;
    changes) ((position == 0)) && words='--since' ;;
    rollback)
      # The profile that `forma rollback` reads.
      local profile=${FORMA_ROOT:-}/nix/var/nix/profiles/nix-config-system link
      [[ -e ${FORMA_ROOT:-}/etc/NIXOS ]] && profile=${profile%/*}/system
      for link in "$profile"-*-link; do
        [[ -L $link ]] || continue
        link=${link#"$profile-"}
        words+=" ${link%-link}"
      done
      ;;
    ai) case $position in 0) words='prepare' ;; 1) words='build model' ;; esac ;;
    hotspot) [ "$position" = 0 ] && words='prepare' ;;
    noctalia)
      case ${args[0]:-} in
        '') words='capture deploy' ;;
        capture) words='--dry-run --check' ;;
        deploy) words='--dry-run --replace-overrides --recover' ;;
      esac
      ;;
  esac
  mapfile -t COMPREPLY < <(compgen -W "$words" -- "$cur")
}

complete -F _forma forma
