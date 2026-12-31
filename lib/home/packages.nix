# The logical names of the packages that Forma installs into this home, with
# their owners (the operator command and the catalog's Home Manager packages),
# and the names of the packages that the home installs outside them. The
# generation carries both lists as nix-config-packages.json and
# nix-config-home-packages.json, so `forma packages` compares names with the active
# generation, never store paths.
{ config, lib, ... }:
let
  listed = builtins.attrNames config.forma.packages ++ map lib.getName config.forma.installedPackages;
in
{
  options.forma = {
    packages = lib.mkOption {
      type = lib.types.attrsOf lib.types.str;
      default = { };
      internal = true;
      description = "Logical names of the packages that Forma installs into this home, with the owner of each.";
    };
    installedPackages = lib.mkOption {
      type = lib.types.listOf lib.types.package;
      internal = true;
      readOnly = true;
      description = "The derivations that Forma's own package entries install into this home.";
    };
    homePackages = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      internal = true;
      readOnly = true;
      description = "Names of the packages in `home.packages` that no Forma package entry installs, such as those of Home Manager programs.";
    };
  };
  config = {
    forma.homePackages = lib.subtractLists listed (lib.unique (map lib.getName config.home.packages));
    home.extraBuilderCommands = ''
      cp ${builtins.toFile "nix-config-packages.json" (builtins.toJSON (builtins.attrNames config.forma.packages))} "$out/nix-config-packages.json"
      cp ${builtins.toFile "nix-config-home-packages.json" (builtins.toJSON config.forma.homePackages)} "$out/nix-config-home-packages.json"
    '';
  };
}
