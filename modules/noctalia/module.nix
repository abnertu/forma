# The desktop session starts the native Noctalia shell.
{
  config,
  lib,
  inputs,
  ...
}:
let
  unstable = inputs.nixpkgs-unstable.legacyPackages.${config.nixpkgs.hostPlatform};
in
{
  # Package inventory of logical names. modules/packages/catalog.nix maps them
  # and tells you how to change them. `required` lists the packages that a Forma
  # unit, session, alias or configuration file starts or loads.
  packageInventory.noctalia = {
    enable = config.desktop.enable;
    required = [ "noctalia" ];
  };
  nixos.modules = lib.optional config.desktop.enable {
    nixpkgs.overlays = [ (_: _: { inherit (unstable) noctalia; }) ];
  };
}
