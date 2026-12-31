# NixOS policy messages: each configuration that the NixOS platform does not
# support fails evaluation with a message that names the option and NixOS.
{
  lib,
  pkgs,
  inputs,
}:
let
  failed =
    extra:
    map (check: check.message) (
      lib.filter (check: !check.assertion)
        (import ../lib/eval-configuration.nix {
          inherit lib inputs;
          modules = [ ./fixtures/nixos/configuration.nix ] ++ extra;
        }).config.assertions
    );
  # Each case: a module and a fragment of the message it must produce.
  cases = {
    role = {
      module = {
        role = lib.mkForce "runner";
      };
      expect = "role = \"runner\" is not supported on NixOS";
    };
    extensions = {
      module.arch.extensions.fixture = {
        label = "fixture";
        adapter = ./fixtures/extension/adapter.py;
      };
      expect = "arch.extensions is Arch-only and not supported on NixOS";
    };
    hold = {
      module.packages.curl.hold = true;
      expect = "packages.curl.hold and manage = false are not supported on NixOS";
    };
    # NixOS installs each package from its nixpkgs path; tryEval turns a
    # nixpkgs throw alias into a failed rule.
    missingPackage = {
      module.packages.fixture-missing = { };
      expect = "packages.fixture-missing.nix: nixpkgs has no package fixture-missing";
    };
    packageSet = {
      module.packages.fixture-set.nix = "lib";
      expect = "packages.fixture-set.nix: nixpkgs has no package lib";
    };
    packageAlias = {
      module.packages.fixture-alias.nix = "AusweisApp2";
      expect = "packages.fixture-alias.nix: nixpkgs has no package AusweisApp2";
    };
    reservedEtc = {
      module.environment.etc.hostname.text = "other\n";
      expect = "environment.etc.\"hostname\" names a path that NixOS writes";
    };
  };
  # Each unsupported feature, switched on.
  unsupported = {
    "programs.ai.llama.enable".programs.ai.llama.enable = true;
    "programs.ai.claudeDesktop.enable".programs.ai.claudeDesktop.enable = true;
    "services.gitlabRunner.enable".services.gitlabRunner = {
      enable = true;
      configFiles = [ ./fixtures/runner-public/instances/frontend.toml ];
    };
    "programs.sunshine.enable".programs.sunshine.enable = true;
    "networking.hotspot.enable".networking.hotspot = {
      enable = true;
      connection = "fixture-ap";
      ssid = "Fixture";
      interface = "wifi0";
      uplink = "eth0";
      channel = 36;
      address = "192.0.2.1/24";
    };
    "services.powerpanel.enable".services.powerpanel.enable = true;
    "hardware.openrazer.enable".hardware.openrazer.enable = true;
    "boot.grub.kernelParams".boot.grub.kernelParams = [ "quiet" ];
    "security.fileCapabilities".security.fileCapabilities = [
      {
        package = "iputils";
        path = "/usr/bin/ping";
        capability = "cap_net_raw+ep";
      }
    ];
    "systemd.user.enabledUnits".systemd.user.enabledUnits = [ "example.service" ];
    "arch.snapshot".arch.snapshot = "2026-12-01";
    "arch.mirrors".arch.mirrors = [ "https://mirror.example.org/archlinux/$repo/os/$arch" ];
    "arch.aurLock".arch.aurLock = ./fixtures/aur.lock;
  };
  allCases =
    cases
    // lib.mapAttrs (option: module: {
      inherit module;
      expect = "${option} is not supported on NixOS";
    }) unsupported;
  results = lib.mapAttrs (
    _: case: lib.any (message: lib.hasInfix case.expect message) (failed [ case.module ])
  ) allCases;
  missing = builtins.attrNames (lib.filterAttrs (_: ok: !ok) results);
  # The NixOS system of the fixture with one more NixOS module.
  systemWith =
    module: nixosModule:
    ((import ../lib/mk-flake.nix { inherit inputs; }) {
      modules = [
        ./fixtures/nixos/configuration.nix
        ./fixtures/nixos/generation-1.nix
        module
      ];
      nixosModules = [
        ./fixtures/nixos/hardware.nix
        nixosModule
      ];
    }).nixosConfigurations.nixfixture.config;
  systemMessages =
    config: map (check: check.message) (lib.filter (check: !check.assertion) config.assertions);
  # NixOS's own nftables service flushes the Nacre table: the NixOS system refuses it.
  nftablesMessages = systemMessages (systemWith { } { networking.nftables.enable = true; });
  grubWith =
    loader:
    systemWith {
      boot.grub.password = {
        user = "owner";
        hashFile = "/etc/nix-config-secrets/grub-password";
      };
    } { boot.loader.grub = loader; };
  grubLoader = {
    enable = lib.mkForce true;
    devices = [ "nodev" ];
  };
  grubProtected = grubWith grubLoader;
  grubMessages =
    loader: lib.filter (lib.hasPrefix "boot.grub.password") (systemMessages (grubWith loader));
  # A drop-in restarts or reloads its unit and never enables it, as on Arch.
  dropinService =
    (systemWith {
      systemd.services.fixture-dropin = {
        overrideStrategy = "asDropin";
        reloadTriggers = [ "one" ];
      };
    } { }).systemd.services.fixture-dropin;
  # The desktop fixture's Noctalia with the Nacre patch on or off.
  desktopNoctalia =
    patch:
    ((import ../lib/mk-flake.nix { inherit inputs; }) {
      modules = [
        ./fixtures/nixos-desktop/configuration.nix
        { desktop.noctalia.patch = lib.mkForce patch; }
      ];
    }).nixosConfigurations.nixdesktop.pkgs.noctalia;
  patchedNoctalia = desktopNoctalia true;
in
assert lib.assertMsg (
  patchedNoctalia.drvPath != (desktopNoctalia false).drvPath
) "desktop.noctalia.patch leaves the NixOS noctalia package unchanged";
assert lib.assertMsg (lib.any (lib.hasInfix "networking.nftables.enable flushes") nftablesMessages)
  "NixOS accepts networking.nftables.enable";
assert lib.assertMsg (
  grubProtected.boot.loader.grub.users.owner.hashedPasswordFile
  == "/etc/nix-config-secrets/grub-password"
  && grubMessages grubLoader == [ ]
) "NixOS does not take boot.grub.password";
assert lib.assertMsg (lib.any (lib.hasInfix "needs GRUB;") (
  grubMessages { }
)) "NixOS accepts boot.grub.password without GRUB";
assert lib.assertMsg (lib.any (lib.hasInfix "would wait for the password") (
  grubMessages (grubLoader // { default = "saved"; })
)) "NixOS accepts a default that waits for the password";
assert lib.assertMsg (
  dropinService.wantedBy == [ ] && dropinService.reloadTriggers == [ "one" ]
) "a drop-in without text enables its unit on NixOS, or loses its triggers";
assert lib.assertMsg (failed [ ] == [ ]) "the NixOS fixture fails: ${toString (failed [ ])}";
assert lib.assertMsg (missing == [ ]) "missing NixOS messages: ${toString missing}";
pkgs.runCommand "nixos-policy" { } "touch $out"
