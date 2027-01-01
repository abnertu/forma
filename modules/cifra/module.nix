# The Secret Service of the desktop: Cifra keeps the secrets of the applications
# and of Git. The password that opens the session lock unlocks it.
{
  config,
  lib,
  pkgs,
  inputs,
  ...
}:
let
  baseline = (import ../../lib/baseline.nix lib).value;
  cfg = config.services.cifra;
  nixos = config.deployment.platform == "nixos";
  # From the source of the input: a read of the packaged files would build Cifra
  # during each evaluation.
  pam = import "${inputs.cifra}/nix/pam.nix" {
    inherit lib;
    cifra = "${cfg.package}/bin/cifra";
  };
in
{
  options.services.cifra = {
    enable =
      lib.mkEnableOption "Cifra as the Secret Service of the desktop session of the deployment user"
      // {
        default = config.desktop.sessionLock.active;
        defaultText = lib.literalMD "true while the session of the deployment user starts locked";
      };
    active = lib.mkOption {
      type = lib.types.bool;
      readOnly = true;
      internal = true;
      default = config.desktop.enable && cfg.enable;
      description = "Whether the desktop session has Cifra.";
    };
    package = lib.mkOption {
      type = lib.types.package;
      readOnly = true;
      internal = true;
      default = inputs.cifra.packages.${pkgs.stdenv.hostPlatform.system}.default;
      defaultText = lib.literalMD "the default package of the flake of Cifra";
      description = "The programs, the user units and the D-Bus file.";
    };
    pamLock = lib.mkOption {
      type = lib.types.str;
      readOnly = true;
      internal = true;
      default = lib.trim pam.lock;
      defaultText = lib.literalMD "the line of Cifra";
      description = "PAM line that gives the password of the session lock to the keyring.";
    };
  };

  config = lib.mkIf cfg.active {
    # The keyring takes the new password when the user changes the login password.
    environment.etc."pam.d/passwd" = lib.mkIf (!nixos) {
      adopt = baseline true;
      text = baseline pam.passwd;
    };
    nixos.modules = [
      {
        security.pam.services.passwd.rules.password = {
          # The `sufficient` of nixpkgs ends the stack before the line of Cifra.
          unix.control = lib.mkOverride 90 "requisite";
          # After each other rule.
          cifra = pam.passwdRule // {
            order = 99999;
          };
        };
      }
    ];
  };
}
