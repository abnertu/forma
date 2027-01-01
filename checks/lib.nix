# Build fixtures through the same entry points as the real deployment.
{ inputs, lib }:
rec {
  # The module path of the Python tests. Only this file is on it, so a change of
  # another file here builds no Python test again.
  testModules = lib.fileset.toSource {
    root = ./.;
    fileset = ./testing.py;
  };
  # The check of one Python test file. The test reads its inputs by their names
  # from the JSON in TEST_INPUTS, so a wrong name stops it. `setup` runs before.
  pythonTest =
    pkgs: name:
    {
      file,
      inputs ? { },
      python ? pkgs.python3,
      packages ? [ ],
      setup ? "",
    }:
    pkgs.runCommand name
      {
        nativeBuildInputs = [ python ] ++ packages;
        PYTHONPATH = testModules;
        TEST_INPUTS = builtins.toJSON inputs;
      }
      ''
        ${setup}
        python ${file}
        touch "$out"
      '';
  # The flake inputs with another default package of Cifra. Its package `fixture`
  # has the units and no guard, so only a test may take it.
  withCifra =
    package:
    inputs
    // {
      cifra = inputs.cifra // {
        packages.x86_64-linux = inputs.cifra.packages.x86_64-linux // {
          default = inputs.cifra.packages.x86_64-linux.${package};
        };
      };
    };
  modules = extra: [ ./fixtures/configuration.nix ] ++ extra;
  evaluate =
    extra:
    import ../lib/eval-configuration.nix {
      inherit lib inputs;
      modules = modules extra;
    };
  # The machine flake outputs of the fixture with extra modules.
  flake = extra: (import ../lib/mk-flake.nix { inherit inputs; }) { modules = modules extra; };
  home = extra: username: (flake extra).homeConfigurations."${username}@fixture";
  # A second login account with only the named profiles and home modules.
  login =
    {
      homeDirectory,
      profiles ? [ ],
      modules ? [ ],
      development ? { },
      sources ? { },
    }:
    {
      description = "Fixture login";
      inherit homeDirectory development sources;
      stateVersion = "26.05";
      profiles = lib.genAttrs (builtins.attrNames (import ../profiles)) (name: {
        enable = builtins.elem name profiles;
      });
      modules =
        lib.genAttrs
          (builtins.attrNames (lib.concatMapAttrs (_: entry: entry.switches or { }) (import ../modules)))
          (name: {
            enable = builtins.elem name modules;
          });
    };
}
