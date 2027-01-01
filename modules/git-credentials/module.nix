# Where Git keeps its credentials, and Pass as an optional store.
{ config, lib, ... }:
let
  inherit (lib) mkOption types;
  cfg = config.programs.git;
  manager = config.resolvedPackages.git-credential-manager.install or false;
  provider = config.services.gnomeKeyring.active || config.services.cifra.active;
  # Only the session of the deployment user unlocks a keyring.
  withoutKeyring = if config.programs.pass.enable && manager then "pass" else "none";
in
{
  options.programs = {
    pass.enable = lib.mkEnableOption "Pass, the GPG password store, in each account with the `dev` profile";
    git = {
      credentialStore = mkOption {
        type = types.enum [
          "secret-service"
          "pass"
          "none"
        ];
        default = if provider && manager then "secret-service" else withoutKeyring;
        defaultText = lib.literalMD "`secret-service` with `services.gnomeKeyring` or `services.cifra` on a desktop, else `pass` with `programs.pass`, else `none`";
        description = "Where Git Credential Manager keeps the credentials of Git over HTTPS, in each account with the `dev` profile. `secret-service` is the keyring of the desktop session, and applies to the deployment user; other accounts use Pass or nothing. `none` writes no credential setting.";
      };
      credentialStoreOf = mkOption {
        type = types.functionTo types.str;
        readOnly = true;
        internal = true;
        default =
          username:
          if cfg.credentialStore == "secret-service" && username != config.deployment.username then
            withoutKeyring
          else
            cfg.credentialStore;
        defaultText = lib.literalMD "the store of an account";
        description = "The credential store of the account with this name.";
      };
    };
  };
}
