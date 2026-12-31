# Packages that only the full container generation declares. The withdrawal
# generation leaves this module out, so its update removes them.
{ lib, ... }:
let
  fixtureLock = builtins.fromJSON (builtins.readFile ../fixtures/aur.lock);
in
{
  packages.fdupes = { };
  # The repository has a newer version with the same epoch, so an update without
  # the hold would replace this build.
  # The update replaces the repository fdupes with this build; the withdrawal
  # generation drops both, so its update removes the package.
  arch.patched = [
    {
      name = "fdupes";
      version = "1:0.0.1-1";
      marker = "forma-fixture-1";
      pkgbuild = "${./patched-fdupes}";
      # The package has no command of its own name.
      program = "forma-fdupes";
      option = "fixture.patch";
    }
  ];
  # A synthetic AUR split base (aur-fixture), which the script seeds as the
  # clone of the base. The commit is the first one that the script makes.
  packages.forma-aur-fixture-a.arch.aur = true;
  arch.aurLock = lib.mkForce (
    builtins.toFile "aur.lock" (
      builtins.toJSON (
        lib.recursiveUpdate fixtureLock {
          packages.forma-aur-fixture-a = {
            base = "forma-aur-fixture";
            commit = "5e274e25e150c8f9a6946118c135cb58740d6965";
            maintainer = null;
            version = "0.0.1-1";
          };
        }
      )
    )
  );
}
