# scripts/source_files.py on a copy of each tracked file, or for
# powershell-source on the PowerShell files alone, so that other changes do not
# run it again.
{ lib, pkgs }:
let
  inherit (lib) fileset;
  sourceTools = import ./source-tools.nix { inherit lib pkgs; };
  tracked = fileset.gitTracked ../.;
  powershell = fileset.intersection tracked (
    fileset.unions [
      (fileset.fileFilter (file: file.hasExt "ps1" || file.hasExt "psd1") ../.)
      ../scripts/source_files.py
    ]
  );
  check =
    name: files: program: commands:
    pkgs.runCommand name { nativeBuildInputs = [ (sourceTools.program program) ]; } ''
      cd ${
        fileset.toSource {
          root = ../.;
          fileset = files;
        }
      }
      # PowerShell and the QML tools write below the home directory.
      export HOME=$TMPDIR
      ${lib.concatStringsSep "\n" commands}
      touch "$out"
    '';
in
{
  source-format = check "source-format" tracked {
    tools = sourceTools.formatters;
    env = { };
  } [ "source-files check-format --skip PowerShell" ];
  source-lint = check "source-lint" tracked {
    tools = sourceTools.linters;
    env = sourceTools.linterEnv;
  } [ "source-files lint --skip PowerShell" ];
  # PSScriptAnalyzer can hang.
  powershell-source =
    check "powershell-source" powershell
      {
        tools = sourceTools.powershell;
        env = sourceTools.powershellEnv;
      }
      [
        "timeout 120 source-files check-format --only PowerShell"
        "timeout 120 source-files lint --only PowerShell"
      ];
}
