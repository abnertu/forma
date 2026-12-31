# The development profile: Neovim, Herdr, GitHub CLI, Node.js, Git credentials
# and pass.
{
  config,
  lib,
  pkgs,
  formaConfig,
  ...
}:
let
  baseline = import ../../lib/baseline.nix lib;
  store = formaConfig.programs.git.credentialStoreOf config.home.username;
in
{
  programs.password-store = lib.mkIf formaConfig.programs.pass.enable (
    baseline.tree {
      enable = true;
      package = pkgs.pass;
    }
  );
  programs.git.settings.credential = lib.mkIf (store != "none") {
    credentialStore = baseline.value (if store == "pass" then "gpg" else "secretservice");
    # The empty value drops the helpers of the system configuration.
    helper = baseline.value [
      ""
      "${formaConfig.desktop.paths.bin}/git-credential-manager"
    ];
  };
}
