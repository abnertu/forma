# Repository checks: the forma CLI, deployment ordering, the deployment wrapper's interface and the Justfile.
{
  pkgs,
  lib,
  archDeployment,
  deploymentName,
  # The fixture's package manifest and home generation, for the forma CLI.
  packageManifest,
  homeGeneration,
  # The `lib` outputs of the fixture machine.
  machineLib,
  hostEngine,
  pythonTest,
}:
let
  forma = import ../lib/cli/forma { inherit lib pkgs hostEngine; };
in
{
  forma-cli = pythonTest "forma-cli" {
    file = ../lib/cli/forma/tests/test_forma.py;
    # One test runs the modules of forma with this interpreter.
    python = pkgs.python3.withPackages (_: [ hostEngine ]);
    packages = [
      pkgs.bash
      pkgs.git
      pkgs.zsh
      pkgs.nix
    ];
    inputs = {
      forma = "${forma}/bin/forma";
      package = ../lib/cli/forma/forma;
      manifest = packageManifest;
      generation = homeGeneration;
      guest = ../modules/winboat/tests/guest-result.json;
    };
  };
  forma-completions = pythonTest "forma-completions" {
    file = "${../lib/cli/forma/tests}/test_completions.py";
    packages = [
      pkgs.bash
      pkgs.zsh
    ];
    inputs = { inherit forma homeGeneration; };
  };
  # The CLI reads these outputs by name, so the real Nix evaluates its expressions.
  checkout-values = pythonTest "checkout-values" {
    file = ../lib/cli/forma/tests/test_checkout.py;
    python = pkgs.python3.withPackages (packages: [
      hostEngine
      packages.tomli-w
    ]);
    packages = [
      pkgs.git
      pkgs.nix
    ];
    inputs = {
      cli = ../lib/cli/forma;
      preferences = ../modules/noctalia/preferences;
      values = pkgs.writeText "checkout-values.json" (
        builtins.toJSON { inherit (machineLib) checkhealth noctalia; }
      );
    };
  };
  install-iso-guard = pythonTest "install-iso-guard" {
    file = "${../scripts}/tests/test_install_iso.py";
    packages = [
      pkgs.bash
      pkgs.git
    ];
    inputs = {
      modules = ../lib/cli/forma/forma;
      entry = "${../scripts}/install.sh";
    };
  };
  update-patched = pythonTest "update-patched" {
    file = "${../scripts}/tests/test_update_patched.py";
    packages = [ pkgs.git ];
    inputs = {
      script = "${../scripts}/update_patched.py";
      modules = ../lib/cli/forma/forma;
    };
  };
  land-update = pythonTest "land-update" {
    file = "${../scripts}/tests/test_land_update.py";
    packages = [ pkgs.git ];
    inputs.script = "${../scripts}/land_update.py";
  };
  build-checks = pythonTest "build-checks" {
    file = ../scripts/tests/test_build_checks.py;
    inputs.script = ../scripts/build_checks.py;
  };
  deployment-ordering = pythonTest "deployment-ordering" {
    file = ../platforms/arch/deployment/tests/test_deployment.py;
    packages = [
      pkgs.bash
      pkgs.coreutils
    ];
    inputs = {
      deploy = ../platforms/arch/deployment/deploy.sh;
      home = ../platforms/arch/deployment/home/switch.sh;
      output = ../lib/cli/output.sh;
    };
  };
  arch-switch-interface = pkgs.runCommand "arch-switch-interface-check" { } ''
    # The packaged deployment wrapper rejects modes before touching live state.
    status=0
    ${archDeployment}/bin/${deploymentName} --plan --update >out 2>err || status=$?
    test "$status" -eq 2
    touch "$out"
  '';
  justfile =
    let
      source = lib.fileset.toSource {
        root = ../.;
        fileset = lib.fileset.unions [
          ../Justfile
          ../lib/cli/nix.sh
          ../lib/cli/output.sh
          ../scripts/build_checks.py
          ./tests/test_cli.py
        ];
      };
    in
    pythonTest "justfile-check" {
      file = "${source}/checks/tests/test_cli.py";
      packages = [
        pkgs.bash
        pkgs.coreutils
        pkgs.just
      ];
      inputs = { inherit source; };
    };
}
