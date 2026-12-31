#!/usr/bin/env bash
# Install or upgrade Forma on Arch Linux. Run the copy on main:
#   bash <(curl -fsSL https://raw.githubusercontent.com/abnertu/forma/main/scripts/install.sh)
# Prepares the native prerequisites only when one is missing. Then it runs
# `upgrade self` with the forma that an existing checkout pins, else `install`
# (with `--repo` when FORMA_REPO is set) with the forma of main or FORMA_REF.

set -euo pipefail

# The GitHub repository (lib/cli/forma/forma/upgrade.py URL), the ISO
# bootstrap state and its continuation (scripts/iso_bootstrap.py STATE, which
# writes request.json, completed and forma-continue), and the Nix daemon
# configuration.
readonly repository=abnertu/forma
readonly ref=${FORMA_REF:-}
readonly source=github:$repository${ref:+/$ref}
readonly bootstrap_state=/var/lib/nix-config/bootstrap
readonly continue_command=/usr/local/bin/forma-continue
readonly nix_conf=/etc/nix/nix.conf

usage() {
  cat <<'EOF'
usage: install.sh [--help] [--iso [--plan] [--disk PATH]]

Install or upgrade Forma on Arch Linux:
  1. When a prerequisite is missing: enable [multilib] and install
     base-devel, git, nix and just with pacman -Syu.
  2. Configure /etc/nix/nix.conf, start nix-daemon.service, and add the
     login user to wheel.
  3. Find the checkout: FORMA_DIR, else $XDG_CONFIG_HOME/forma
     (XDG_CONFIG_HOME defaults to ~/.config).
  4. With a flake there: run `forma upgrade self`.
     Without one: run `forma install`, or `forma install --repo $FORMA_REPO`.

Environment:
  FORMA_REPO  machine repository to clone into a new checkout
  FORMA_DIR   checkout to use
  FORMA_REF   branch, tag or commit of Forma that installs a new machine, and
              that its flake pins (default: main)
  FORMA_YES   1: run without questions on an installed Arch system
EOF
}

if [[ ${1:-} == "--help" || ${1:-} == "-h" ]]; then
  usage
  exit 0
fi

if [[ ${1:-} == --iso || -d /run/archiso ]]; then
  if [[ ${1:-} == --iso ]]; then shift; fi
  iso_payload=''
  if [[ -n $iso_payload ]]; then
    iso_helper=$(mktemp --suffix=.pyz)
    trap 'rm -f -- "$iso_helper"' EXIT
    printf '%s' "$iso_payload" | base64 --decode >"$iso_helper"
    /usr/bin/python3 "$iso_helper" "$@"
    exit
  else
    # Bash names no source for a script on stdin.
    launcher=${BASH_SOURCE[0]:-/dev/stdin}
    if [[ $launcher != */* ]]; then launcher=./$launcher; fi
    if [[ ! -f ${launcher%/*}/install_iso.py ]]; then
      # A copy without its checkout builds the launcher from one exact commit.
      download=(curl --fail --location --show-error --silent --retry 3 --max-time 120)
      sources=$(mktemp --directory)
      trap 'rm -rf -- "$sources"' EXIT
      commit=$("${download[@]}" --header 'Accept: application/vnd.github.sha' \
        "https://api.github.com/repos/$repository/commits/${ref:-main}")
      "${download[@]}" --output "$sources/core.tar.gz" "https://github.com/$repository/archive/$commit.tar.gz"
      tar -xzf "$sources/core.tar.gz" -C "$sources" --strip-components=1
      python3 "$sources/scripts/build_install_asset.py" "$sources/install.sh" \
        --ref "github:$repository/$commit" --machine-input "$source"
      bash "$sources/install.sh" --iso "$@"
      exit
    fi
    # A checkout keeps rules.py in the forma package; the bundle carries it.
    PYTHONPATH="${launcher%/*}/../lib/cli/forma/forma${PYTHONPATH:+:$PYTHONPATH}" \
      exec python3 "${launcher%/*}/install_iso.py" "$@"
  fi
fi

prepare_only=0
if [[ ${1:-} == --prepare-only ]]; then
  prepare_only=1
  shift
fi
if (($#)); then
  usage >&2
  exit 2
fi

if [[ ! -f /etc/arch-release ]]; then
  printf 'error: install.sh only supports Arch Linux\n' >&2
  exit 1
fi

if ((EUID == 0)); then
  printf 'error: run install.sh as your regular login user with sudo privileges, not root\n' >&2
  exit 1
fi

if ((!prepare_only)) && [[ -x $continue_command && -f $bootstrap_state/request.json && ! -f $bootstrap_state/completed ]]; then
  exec "$continue_command"
fi

login_user=$(id --user --name)
printf '==> Forma for user: %s\n' "$login_user"

# 1. Native base dependencies. Declared lib32 packages require [multilib].
packages=(base-devel git nix just)
multilib=1
pacman-conf --repo multilib Server >/dev/null 2>&1 || multilib=0
missing=$(pacman -T "${packages[@]}" || true)
if ((!multilib)) || [[ -n $missing ]]; then
  printf '==> Enabling [multilib] and installing native packages (%s)...\n' "${packages[*]}"
  if ((!multilib)); then
    if grep -Fxq '#[multilib]' /etc/pacman.conf; then
      sudo sed -i '/^#\[multilib\]$/{s/^#//;n;s/^#Include/Include/}' /etc/pacman.conf
    else
      printf '\n[multilib]\nInclude = /etc/pacman.d/mirrorlist\n' | sudo tee -a /etc/pacman.conf >/dev/null
    fi
  fi
  # A mirror can serve a package without its signature, which pacman fetches
  # only from that mirror. With an archive date, download again from it alone.
  if grep -q '^CacheServer' /etc/pacman.d/mirrorlist 2>/dev/null &&
    ! sudo pacman -Syu --needed --noconfirm --downloadonly "${packages[@]}"; then
    printf '%s\n' 'A mirror failed; downloading the rest from the archive date'
    archive=$(mktemp)
    pacman-conf | grep -v '^CacheServer' >"$archive"
    # The archive can stall. Each run continues the last one, up to three
    # times, as lib/cli/forma/forma/downloads.py does.
    for run in 1 2 3; do
      ((run == 1)) || printf 'The archive download failed; downloading the rest again (%d of 3)\n' "$run"
      status=0
      sudo pacman --config "$archive" -Su --needed --noconfirm --downloadonly "${packages[@]}" || status=$?
      # A run that a signal ended is not repeated.
      ((status > 0 && status < 128)) || break
    done
    rm -f "$archive"
    ((status == 0)) || exit "$status"
  fi
  sudo pacman -Syu --needed --noconfirm "${packages[@]}"
else
  printf '==> Native packages are present\n'
fi

# 2. Nix, the daemon and wheel.
if [[ ! -f $nix_conf ]] || ! grep -Fq experimental-features "$nix_conf"; then
  sudo mkdir -p /etc/nix
  printf 'experimental-features = nix-command flakes\n' | sudo tee -a "$nix_conf" >/dev/null
fi
# Write the block arch-switch owns, so deployment adopts it instead of adding a
# second trusted-users entry. The install line (core/receipts.py INSTALL_LINE)
# marks a host of this Forma that no deployment has touched yet. http2 = false
# matches the nix.settings baseline in modules/system/module.nix.
if ! grep -Fq trusted-users "$nix_conf"; then
  printf '# BEGIN nix-config settings\n# nix-config install 1\nhttp2 = false\ntrusted-users = root @wheel %s\n# END nix-config settings\n' \
    "$login_user" | sudo tee -a "$nix_conf" >/dev/null
fi
if [[ ! -d /nix/var/nix/daemon-socket ]]; then
  sudo systemd-tmpfiles --create /usr/lib/tmpfiles.d/nix-daemon.conf
fi
if [[ ! -d /nix/store ]]; then
  sudo nix-store --store local --init
fi
sudo systemctl enable --now nix-daemon.service

joined_wheel=0
if ! id -nG "$login_user" | tr ' ' '\n' | grep -Fxq wheel; then
  sudo gpasswd -a "$login_user" wheel
  joined_wheel=1
fi

if ((prepare_only)); then
  if ((joined_wheel)); then
    printf 'You joined wheel. Sign in again before you resume.\n' >&2
    exit 1
  fi
  exit 0
fi

# 3. The checkout.
config_home=${XDG_CONFIG_HOME:-$HOME/.config}
if [[ -n ${FORMA_DIR:-} ]]; then
  [[ -e $FORMA_DIR/flake.nix ]] || {
    printf 'error: FORMA_DIR=%s has no flake.nix\n' "$FORMA_DIR" >&2
    exit 1
  }
  # Nix reads a relative path without ./ as the name of a flake.
  checkout=$(realpath -- "$FORMA_DIR")
else
  checkout=$config_home/forma
  # A new checkout beside the one of the old project name would be a second machine.
  if [[ ! -e $checkout/flake.nix && -e $config_home/nacre/flake.nix ]]; then
    printf 'error: %s has the old project name; move it to %s first\n' "$config_home/nacre" "$checkout" >&2
    exit 1
  fi
fi

# 4. Upgrade an existing checkout, or install a new one.
if [[ -e $checkout/flake.nix ]]; then
  # The forma that the checkout pins, so that the command matches the pin.
  command=(nix run "$checkout#forma" -- --dir "$checkout" upgrade self)
  if [[ -n ${FORMA_REPO:-} ]]; then
    origin=$(git -C "$checkout" remote get-url origin 2>/dev/null || true)
    [[ $origin == "$FORMA_REPO" ]] ||
      printf 'warning: %s has origin %s, not FORMA_REPO %s; upgrading it\n' \
        "$checkout" "${origin:-(none)}" "$FORMA_REPO" >&2
  fi
else
  # --refresh: Nix otherwise keeps the commit of a branch for an hour.
  command=(nix run --refresh "$source#forma" -- --dir "$checkout" install)
  if [[ -n ${FORMA_REPO:-} ]]; then
    command+=(--repo "$FORMA_REPO")
  elif [[ -n $ref ]]; then
    command+=(--forma-input "$source")
  fi
fi
yes=0
[[ ${FORMA_YES:-} != 1 ]] || {
  yes=1
  command+=(--yes)
}

printf '\n==> Prerequisites are ready\n'
if ((joined_wheel)); then
  # Deployment needs wheel in this session.
  printf 'You joined wheel. In a new login session, run:\n  %s\n' "${command[*]}"
elif ((yes)); then
  exec "${command[@]}"
elif [[ ! -t 0 || ! -t 1 ]]; then
  printf 'Without a terminal, run:\n  %s\nor rerun with FORMA_YES=1.\n' "${command[*]}"
else
  read -rp "Run ${command[*]}? [Y/n] " answer
  if [[ ${answer:-y} == [Yy]* ]]; then
    exec "${command[@]}"
  fi
  printf 'Later: %s\n' "${command[*]}"
fi
