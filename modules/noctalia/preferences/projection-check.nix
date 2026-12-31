# Build the real Home Manager configuration with and without preferences.
{
  pkgs,
  fixtures,
  pythonTest,
}:
let
  inherit (pkgs) lib;
  home = extra: (fixtures.home [ { users.users.fixture = extra; } ] "fixture").activationPackage;
in
pythonTest "noctalia-preferences-check" {
  file = ./tests/check_projection.py;
  inputs = {
    baseline = home { home.workstation.noctalia.preferencesFile = lib.mkForce null; };
    merged = home { };
    disabled = home { modules.noctalia-config.enable = false; };
  };
}
