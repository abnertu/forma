# Exercise real composition with a synthetic controller, never host state.
{
  inputs,
  pkgs,
  adapterPython,
  pythonTest,
}:
let
  inherit (pkgs.stdenv.hostPlatform) system;
  controller = pkgs.writeScriptBin "runnerctl" ''
    #!${pkgs.python3}/bin/python3
    import argparse
    import json
    import tomllib
    from pathlib import Path

    parser = argparse.ArgumentParser()
    parser.add_argument("--platform", choices=["arch"], required=True)
    parser.add_argument("--config", action="append", type=Path, required=True)
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("command", choices=["validate", "preflight", "plan", "reconcile", "purge"])
    parser.add_argument("instance", nargs="?")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    for file in args.config:
        document = tomllib.loads(file.read_text())
        base = file.parent / document["extends"]
        tomllib.loads(base.read_text())
    if args.command == "validate":
        print(json.dumps(sorted(file.stem for file in args.config)))
    else:
        assert args.instance in [file.stem for file in args.config]
        if args.command == "plan":
            assert args.json
            print(json.dumps([{"kind": "-", "text": "synthetic configured controller"}]))
  '';
  files = [
    ../../../checks/fixtures/runner-deployment/frontend.toml
    ../../../checks/fixtures/runner-deployment/dotnet.toml
  ];
  make =
    {
      enable ? null,
      configFiles ? files,
      selectedController ? controller,
      extra ? { },
    }:
    (import ../../../lib/mk-flake.nix {
      inputs = inputs // {
        gitlab-runner.packages.${system}.runnerctl = selectedController;
      };
    })
      {
        modules = [
          ../../../checks/fixtures/configuration.nix
          {
            services.gitlabRunner = {
              inherit configFiles;
            }
            // pkgs.lib.optionalAttrs (enable != null) { inherit enable; };
            # The patched builds are not part of the Runner contract.
            desktop.noctalia.patch = false;
            services.gnomeKeyring.patch = false;
          }
          extra
        ];
      };
  enabled = make { enable = true; };
  disabled = make { };
  # A disabled deployment must not select the controller or read public TOML.
  lazy = make {
    configFiles = [ (builtins.toFile "unread-runner.toml" "[invalid TOML") ];
    selectedController = throw "disabled deployment evaluated its Runner controller";
  };
  without = make { configFiles = [ ]; };
  runner = make { extra.role = "runner"; };
  overridden = make {
    extra = {
      role = "runner";
      # A machine baseline at lib.mkDefault overrides the role's.
      services.gitlabRunner.enable = pkgs.lib.mkDefault false;
    };
  };
  valid =
    arguments: (builtins.tryEval (make arguments).packages.${system}.arch-switch.drvPath).success;
in
assert !(without.apps.${system} ? runnerctl);
assert !(without.packages.${system} ? runnerctl);
assert !without.lib.configuration.services.gitlabRunner.enable;
assert runner.lib.configuration.services.gitlabRunner.enable;
assert !overridden.lib.configuration.services.gitlabRunner.enable;
assert builtins.attrNames runner.homeConfigurations == [ "fixture@fixture" ];
assert
  !valid {
    extra.role = "runner";
    configFiles = [ ];
  };
assert
  !valid {
    extra = {
      role = "runner";
      virtualization.podman.enable = false;
    };
  };
assert valid { enable = true; };
assert
  !valid {
    enable = true;
    configFiles = [ ];
  };
assert
  !valid {
    enable = true;
    extra.virtualization.enable = false;
  };
assert
  !valid {
    enable = true;
    extra.virtualization.podman.enable = false;
  };
assert
  !valid {
    enable = true;
    configFiles = [
      ../../../checks/fixtures/runner-public/instances/frontend.toml
    ];
  };
assert
  !valid {
    enable = true;
    configFiles = [
      ../../../checks/fixtures/runner-deployment/frontend.toml
      ../../../checks/fixtures/runner-public/instances/dotnet.toml
    ];
  };
{
  inherit enabled disabled runner;
  checks = {
    runner-adapter = pythonTest "runner-adapter" {
      file = ./test_adapter.py;
      python = adapterPython;
      inputs = {
        nativeBin = "${pkgs.coreutils}/bin";
        adapter = ../adapter.py;
      };
    };
    runner-feature = pythonTest "runner-feature" {
      file = ./test_feature.py;
      python = adapterPython;
      inputs = {
        enabled = enabled.packages.${system}.arch-switch;
        disabled = disabled.packages.${system}.arch-switch;
        enabledCli = enabled.apps.${system}.runnerctl.program;
        disabledCli = disabled.apps.${system}.runnerctl.program;
        nativeBin = "${pkgs.coreutils}/bin";
        # The test loads the set-up of test_arch_switch.py, and with it these inputs.
        switchTests = ../../../platforms/arch/tests;
        switch = enabled.packages.${system}.arch-switch.program;
        core = ../../../platforms/arch/core;
        download = ../../../platforms/arch/makepkg_download.py;
      };
    };
    runner-integration = pkgs.linkFarm "runner-integration" {
      lazy-disabled-deployment = lazy.packages.${system}.deployment;
      enabled-config = enabled.checks.${system}.gitlab-runner-config;
      disabled-config = disabled.checks.${system}.gitlab-runner-config;
      runner-role-deployment = runner.packages.${system}.deployment;
      runner-role-config = runner.checks.${system}.gitlab-runner-config;
    };
  };
}
