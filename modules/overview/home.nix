# The overview configuration, deployed with the graphical-session switch that
# starts its unit (modules/graphical-session/home.nix).
{
  lib,
  pkgs,
  formaConfig,
  ...
}:
let
  baseline = import ../../lib/baseline.nix lib;
  inherit (formaConfig.desktop) overview paths;
in
lib.mkIf overview.enable {
  xdg.configFile = {
    # The key stays `quickshell`, so a machine's replacement of it keeps working.
    quickshell = {
      source = baseline.value (
        import ./configuration.nix {
          inherit pkgs;
          inherit (paths) bin;
          inherit (overview) layout;
        }
      );
      recursive = baseline.value true;
    };
    # Noctalia renders the file at each change of the theme.
    "noctalia/nix-config-overview.toml" = baseline.tree {
      text = ''
        [theme.templates.user.nix-config-overview]
        input_path = "${./theme.template}"
        output_path = "$XDG_STATE_HOME/nix-config/overview-theme.json"
      '';
    };
  };
}
