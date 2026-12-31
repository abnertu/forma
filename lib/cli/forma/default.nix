# The operator command. It addresses any machine flake through #deployment, so
# the home generation that installs it does not depend on the deployment.
{
  lib,
  pkgs,
  # Forma's own #forma passes its source revision, so install can tell a
  # release build. The home package omits it and stays the same across commits.
  revision ? "",
}:
let
  python = pkgs.python3;
  version = lib.trim (builtins.readFile ../../../VERSION);
  runnerPublicFiles = pkgs.writeText "forma-runner-public-files.nix" ''
    { root, configFilesJSON }:
    let
      lib = import ${pkgs.path + "/lib"};
      public = import ${../../../modules/gitlab-runner/public-files.nix} {
        inherit lib;
        root = /. + root;
        configFiles = builtins.fromJSON configFilesJSON;
      };
      relative = map (lib.removePrefix "''${public.source}/") public.configFiles;
    in { capture = {
      source = toString public.source;
      declaration = "  services.gitlabRunner.configFiles = [\n"
        + lib.concatMapStringsSep "\n"
          (file: "    (./runners + "
            + lib.replaceStrings [ "\r" ] [ "\\r" ] (lib.generators.toPretty { multiline = false; } ("/" + file))
            + ")") relative
        + "\n  ];";
    }; }
  '';

  # The forma package, with the version and the machine template substituted.
  package = python.pkgs.toPythonModule (
    pkgs.runCommand "forma-package" { } ''
      package="$out/${python.sitePackages}/forma"
      mkdir -p "$package"
      cp ${./forma}/*.py "$package/"
      substituteInPlace "$package/cli.py" --subst-var-by version ${lib.escapeShellArg version}
      substituteInPlace "$package/install.py" --subst-var-by templates ${../../../templates/machine}
      substituteInPlace "$package/install.py" --subst-var-by version ${lib.escapeShellArg version}
      substituteInPlace "$package/install.py" --subst-var-by revision ${lib.escapeShellArg revision}
      substituteInPlace "$package/install.py" --subst-var-by runner-public-files ${runnerPublicFiles}
    ''
  );
  environment = python.withPackages (_: [ package ]);
in
pkgs.runCommand "forma"
  {
    nativeBuildInputs = [ pkgs.makeWrapper ];
    meta.mainProgram = "forma";
  }
  ''
    install -Dm644 ${./completions/_forma} "$out/share/zsh/site-functions/_forma"
    install -Dm644 ${./completions/forma.bash} "$out/share/bash-completion/completions/forma"
    makeWrapper ${environment}/bin/python3 "$out/bin/forma" \
      --add-flags "-I -B -m forma" \
      --prefix PATH : ${lib.makeBinPath [ pkgs.git ]}
  ''
