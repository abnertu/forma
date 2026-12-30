# The Secret Service of the desktop: gnome-keyring keeps the secrets of the
# applications and of Git. The password that opens the session lock unlocks it.
{
  config,
  lib,
  pkgs,
  ...
}:
let
  baseline = (import ../../lib/baseline.nix lib).value;
  cfg = config.services.gnomeKeyring;
  nixos = config.deployment.platform == "nixos";
in
{
  options.services.gnomeKeyring = {
    enable = lib.mkEnableOption "gnome-keyring as the Secret Service of the desktop session" // {
      default = true;
    };
    active = lib.mkOption {
      type = lib.types.bool;
      readOnly = true;
      internal = true;
      default = config.desktop.enable && cfg.enable;
      description = "Whether the desktop session has the keyring.";
    };
    pamModule = lib.mkOption {
      type = lib.types.str;
      readOnly = true;
      internal = true;
      # The PAM of NixOS searches only its own module directory.
      default =
        if nixos then "${pkgs.gnome-keyring}/lib/security/pam_gnome_keyring.so" else "pam_gnome_keyring.so";
      defaultText = lib.literalMD "the PAM module of the platform";
      description = "PAM module that unlocks the keyring.";
    };
  };

  config = lib.mkIf cfg.active {
    # On Arch, the package enables its user socket for all users, and its removal
    # disables it. So Nacre declares no unit.
    packageInventory.keyring = {
      enable = true;
      required = [ "gnome-keyring" ];
    };
    # The keyring takes the new password when the user changes the login password.
    environment.etc."pam.d/passwd" = lib.mkIf (!nixos) {
      adopt = baseline true;
      text = baseline ''
        #%PAM-1.0
        auth		include		system-auth
        account		include		system-auth
        password	include		system-auth
        password	optional	${cfg.pamModule}
      '';
    };
    nixos.modulePackages = [ "gnome-keyring" ];
    # nixpkgs builds the daemon without a user unit. The login service of PAM
    # starts it with the session.
    nixos.modules = [
      {
        services.gnome.gnome-keyring.enable = true;
        # It would replace the SSH agent of the user.
        services.gnome.gcr-ssh-agent.enable = false;
        security.pam.services.passwd = {
          enableGnomeKeyring = true;
          # The `sufficient` of nixpkgs ends the stack before the keyring line.
          rules.password.unix.control = lib.mkOverride 90 "requisite";
        };
      }
    ];
  };
}
