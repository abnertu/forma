# Runs the boot loader installer of the pinned nixpkgs with boot.grub.password
# on a temporary boot path: only that shows the mode of the menu and what a
# refused hash file leaves.
{ pkgs, inputs }:
let
  inherit (pkgs) lib;
  boot = "/build/boot";
  hashFile = "/build/grub-password";
  installer =
    password:
    let
      machine = (import ../lib/mk-flake.nix { inherit inputs; }) {
        modules = [
          ./fixtures/nixos/configuration.nix
          ./fixtures/nixos/generation-1.nix
          password
        ];
        nixosModules = [
          ./fixtures/nixos/hardware.nix
          {
            boot.loader.grub = {
              enable = lib.mkForce true;
              fsIdentifier = "provided";
              mirroredBoots = lib.mkForce [
                {
                  path = boot;
                  devices = [ "nodev" ];
                }
              ];
            };
          }
        ];
      };
    in
    machine.nixosConfigurations.nixfixture.config.system.build.installBootLoader;
  protected = installer {
    boot.grub.password = {
      user = "owner";
      inherit hashFile;
    };
  };
  # What the installer reads of a system generation.
  system = pkgs.runCommand "grub-system" { } ''
    mkdir "$out"
    touch "$out"/{kernel,initrd,init,kernel-params}
    echo fixture > "$out/nixos-version"
  '';
in
# fakeroot: the hash file must belong to root.
pkgs.runCommand "nixos-grub" { nativeBuildInputs = [ pkgs.fakeroot ]; } ''
  menu=${boot}/grub/grub.cfg
  mkdir -p ${boot}
  umask 022
  printf 'grub.pbkdf2.sha512.10000.%s.%s\n' A1A1 B2B2 > ${hashFile}
  chmod 600 ${hashFile}
  fakeroot ${installer { }} ${system}
  cp "$menu" plain

  fail() { echo "$1" >&2; exit 1; }
  refused() {
    if fakeroot ${protected} ${system} 2> log; then fail "accepted $1"; fi
    grep -q "$2" log || { cat log >&2; fail "no reason for $1"; }
    if grep -q A1A1 log; then fail "the log holds the hash"; fi
    cmp "$menu" plain
  }
  chmod 644 ${hashFile}
  refused "a readable hash file" "mode 0600 or 0400"
  # A refusal leaves nothing that stops the installer without the option.
  fakeroot ${installer { }} ${system}

  mv ${hashFile} saved
  refused "a missing hash file" ${hashFile}
  mv saved ${hashFile}
  chmod 600 ${hashFile}
  fakeroot ${protected} ${system}
  grep -qx 'password_pbkdf2 owner grub.pbkdf2.sha512.10000.A1A1.B2B2' "$menu"
  [ "$(stat -c %a "$menu")" = 600 ] || fail "the menu is not private"
  touch "$out"
''
