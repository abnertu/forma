# The llama-prepare package that fetches and verifies prepared AI artifacts.
{
  lib,
  pkgs,
  artifacts,
  adapterPython ? pkgs.python3,
}:
let
  # The program with the forma module that it imports, in the layout of the
  # repository.
  program = "${
    lib.fileset.toSource {
      root = ../..;
      fileset = lib.fileset.unions [
        ./prepare.py
        ../../lib/cli/forma/forma/look.py
      ];
    }
  }/modules/ai/prepare.py";
in
(pkgs.runCommand "llama-prepare"
  {
    nativeBuildInputs = [ pkgs.makeWrapper ];
    meta.mainProgram = "llama-prepare";
    config = builtins.toJSON {
      source = {
        inherit (artifacts.source) repository revision installPrefix;
        grammarThreshold = artifacts.source.grammarRepetitionThreshold;
      };
      # One entry for each file, so that each gets its own download and receipt.
      models = lib.concatMap (
        model: map (file: { inherit (model) repository revision; } // file) model.files
      ) (builtins.attrValues artifacts.models);
      lock = "/run/lock/nix-config-llama-prepare.lock";
      workBase = "/var/tmp";
      requireRoot = true;
      checkToolchain = true;
      rootOwnership = true;
    };
    passAsFile = [ "config" ];
  }
  ''
    mkdir -p "$out/bin" "$out/share/llama-prepare"
    cp "$configPath" "$out/share/llama-prepare/config.json"
    makeWrapper ${adapterPython}/bin/python3 "$out/bin/llama-prepare" \
      --add-flags "-I ${program} --config $out/share/llama-prepare/config.json" \
      --prefix PATH : ${
        lib.makeBinPath (
          with pkgs;
          [
            cmake
            git
            ninja
            python3Packages.huggingface-hub
          ]
        )
      }
  ''
)
// {
  inherit program;
}
