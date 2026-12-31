# Manifest of the system adapter, built from the native settings of the
# evaluated configuration. Core writes the drop-ins; the adapter only checks
# that no other source overrides them.
{
  lib,
  pkgs,
  config,
  hostName,
}:
let
  settings = config // {
    hostname = if config.hostname.enable then hostName else null;
  };
  inherit (import ./render.nix { inherit lib config; }) files;
in
{
  manifest = pkgs.writeText "arch-system-settings.json" (
    builtins.toJSON (settings // { inherit files; })
  );
}
