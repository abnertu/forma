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
  testModules,
}:
{
  forma-cli =
    let
      forma = import ../lib/cli/forma { inherit lib pkgs hostEngine; };
    in
    pkgs.runCommand "forma-cli"
      {
        nativeBuildInputs = [
          # One test runs the modules of forma with this interpreter.
          (pkgs.python3.withPackages (_: [ hostEngine ]))
          pkgs.bash
          pkgs.git
          pkgs.zsh
          pkgs.nix
        ];
        PYTHONPATH = testModules;
      }
      ''
        FORMA_FIXTURE_MANIFEST=${packageManifest} FORMA_FIXTURE_GENERATION=${homeGeneration} \
          FORMA_FIXTURE_GUEST=${../modules/winboat/tests/guest-result.json} \
          python ${../lib/cli/forma/tests/test_forma.py} ${forma}/bin/forma ${../lib/cli/forma/forma}
        python ${../lib/cli/forma/tests}/test_completions.py ${forma}
        touch "$out"
      '';
  # The CLI reads these outputs by name, so the real Nix evaluates its expressions.
  checkout-values =
    pkgs.runCommand "checkout-values"
      {
        nativeBuildInputs = [
          (pkgs.python3.withPackages (packages: [
            hostEngine
            packages.tomli-w
          ]))
          pkgs.git
          pkgs.nix
        ];
        values = builtins.toJSON { inherit (machineLib) checkhealth noctalia; };
        passAsFile = [ "values" ];
      }
      ''
        python ${../lib/cli/forma/tests/test_checkout.py} ${../lib/cli/forma} \
          ${../modules/noctalia/preferences} "$valuesPath"
        touch "$out"
      '';
  install-iso-guard =
    pkgs.runCommand "install-iso-guard"
      {
        nativeBuildInputs = [
          pkgs.bash
          pkgs.git
          pkgs.python3
        ];
        PYTHONPATH = testModules;
      }
      ''
        python ${../scripts}/tests/test_install_iso.py ${../lib/cli/forma/forma} ${../scripts}/install.sh
        touch "$out"
      '';
  update-scripts =
    pkgs.runCommand "update-scripts"
      {
        nativeBuildInputs = [
          pkgs.git
          pkgs.python3
        ];
      }
      ''
        PYTHONPATH=${../lib/cli/forma/forma} \
          python ${../scripts}/tests/test_update_patched.py ${../scripts}/update_patched.py
        python ${../scripts}/tests/test_land_update.py ${../scripts}/land_update.py
        python ${../scripts}/tests/test_build_checks.py ${../scripts}/build_checks.py
        touch "$out"
      '';
  deployment-ordering =
    pkgs.runCommand "deployment-ordering"
      {
        nativeBuildInputs = [
          pkgs.python3
          pkgs.bash
          pkgs.coreutils
        ];
      }
      ''
        python ${../platforms/arch/deployment/tests/test_deployment.py} ${../platforms/arch/deployment/deploy.sh} ${../platforms/arch/deployment/home/switch.sh} ${../lib/cli/output.sh}
        touch "$out"
      '';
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
          ./tests/test_cli.py
        ];
      };
    in
    pkgs.runCommand "justfile-check"
      {
        nativeBuildInputs = [
          pkgs.bash
          pkgs.coreutils
          pkgs.just
          pkgs.python3
        ];
        PYTHONPATH = testModules;
      }
      ''
        python ${source}/checks/tests/test_cli.py ${source}
        touch "$out"
      '';
}
