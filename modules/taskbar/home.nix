# The Noctalia plugin with the taskbar and workspaces widgets. The bar layout
# belongs to the operator, so Forma only installs and enables the plugin.
{
  config,
  lib,
  pkgs,
  formaConfig,
  ...
}:
let
  baseline = import ../../lib/baseline.nix lib;
  inherit (formaConfig.desktop) paths taskbar;
  plugin = pkgs.runCommand "noctalia-taskbar" { } ''
    cp -r --no-preserve=mode ${./plugin/taskbar} "$out"
    cat > "$out/paths.luau" <<'EOF'
    return {
      hyprctl = "${paths.bin}/hyprctl",
      python = "${lib.getExe pkgs.python3}",
      scene = "${./scene.py}",
      uwsm = "${paths.bin}/uwsm",
    }
    EOF
  '';
in
lib.mkIf taskbar.enable {
  # Home Manager makes each link again at every activation. With `recursive`,
  # Noctalia would reload each script then, also an unchanged one.
  xdg.dataFile."noctalia/plugins/taskbar".source = baseline.value plugin;
  # Noctalia does not see a new target of the link to the directory.
  systemd.user.services.noctalia.Unit.X-Restart-Triggers = [
    "${config.xdg.dataFile."noctalia/plugins/taskbar".source}"
  ];
  # A [[plugins.source]] here would replace the two sources of Noctalia.
  xdg.configFile."noctalia/nix-config-taskbar.toml" = baseline.tree {
    text = ''
      [plugins]
      enabled = ["forma/taskbar"]
    '';
  };
}
