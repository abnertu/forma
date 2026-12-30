# The gnome-keyring source of the patched build of both platforms. source.json
# holds the pin, with the fields that modules/noctalia/source.nix describes:
#
# - archEpoch: the epoch of the Arch package, which outranks its version.
# - patches: empty after a release with the fix. The build then only follows
#   Arch, until a person removes it.
{ pkgs }:
let
  inherit (pkgs) lib;
  pin = lib.importJSON ./source.json;
  src = {
    domain = "gitlab.gnome.org";
    owner = "GNOME";
    repo = "gnome-keyring";
    tag = pin.version;
    inherit (pin) hash;
  };
  patches = map (name: ./. + "/${name}") pin.patches;
  # Without fuzz, a hunk whose context changed fails instead of moving to a
  # similar place.
  patchFlags = [
    "-p1"
    "-F0"
  ];
  source = pkgs.applyPatches {
    name = "gnome-keyring-${pin.version}-patched-source";
    src = pkgs.fetchFromGitLab src;
    inherit patches patchFlags;
  };
in
{
  inherit (pin) version;
  inherit source;
  epoch = toString pin.archEpoch;
  release = "${pin.archRelease}.${toString pin.patchRevision}";
  # The identity of the patched source, which stays the same with each nixpkgs.
  marker = builtins.hashString "sha256" (
    builtins.toJSON {
      inherit src patchFlags;
      patches = map (builtins.hashFile "sha256") patches;
    }
  );
  # The NixOS package: the recipe of nixpkgs with this source.
  package = pkgs.gnome-keyring.overrideAttrs {
    inherit (pin) version;
    src = source;
    # The own patches of the recipe belong to its version.
    patches = [ ];
  };
}
