# The policy file of Zen Browser, and Bitwarden as an extension of the browser.
{
  config,
  lib,
  pkgs,
  ...
}:
let
  baseline = (import ../../lib/baseline.nix lib).tree;
  cfg = config.programs.zenBrowser;
  json = pkgs.formats.json { };
  # nixpkgs has no Zen Browser.
  installed =
    config.deployment.platform == "arch" && (config.resolvedPackages.zen-browser.install or false);
in
{
  options.programs = {
    zenBrowser.policies = lib.mkOption {
      inherit (json) type;
      default = { };
      example = {
        DisableTelemetry = true;
      };
      description = "[Policies](https://mozilla.github.io/policy-templates/) of Zen Browser, for each account. Forma adds the policies of the Zen package, because this file replaces them. Applies with the package `zen-browser`, on Arch.";
    };
    bitwarden = {
      enable =
        lib.mkEnableOption "the Bitwarden extension in Zen Browser, for each account. A user can switch the extension off in the browser. Applies with the package `zen-browser`, on Arch"
        // {
          default = true;
        };
      active = lib.mkOption {
        type = lib.types.bool;
        readOnly = true;
        internal = true;
        default = installed && config.programs.bitwarden.enable;
        description = "Whether Zen Browser installs Bitwarden.";
      };
    };
  };

  config = lib.mkIf installed {
    programs.zenBrowser.policies = lib.mkMerge [
      # The file of the package, /opt/zen-browser-bin/distribution/policies.json:
      # Zen reads one policy file, and the file in /etc comes first.
      (baseline {
        DisableAppUpdate = true;
        DefaultSerialGuardSetting = 3;
      })
      (lib.mkIf config.programs.bitwarden.active {
        ExtensionSettings."{446900e4-71c2-419f-a6a7-df9c091e268b}" = baseline {
          installation_mode = "normal_installed";
          install_url = "https://addons.mozilla.org/firefox/downloads/latest/bitwarden-password-manager/latest.xpi";
        };
      })
    ];
    environment.etc."zen/policies/policies.json".text = builtins.toJSON {
      inherit (cfg) policies;
    };
  };
}
