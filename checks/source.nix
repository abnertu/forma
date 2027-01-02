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
  # The two checks above pass when source_files.py or blank-lines.py reports
  # nothing. Each case adds one violation, and its language must report it.
  source-gate =
    pkgs.runCommand "source-gate"
      {
        nativeBuildInputs = [
          (sourceTools.program {
            tools = sourceTools.formatters ++ sourceTools.linters;
            env = sourceTools.linterEnv;
          })
        ];
        tree = fileset.toSource {
          root = ../.;
          fileset = fileset.intersection tracked (
            fileset.unions [
              ../scripts/blank-lines.py
              ../scripts/source_files.py
              ../pyproject.toml
              ../statix.toml
              ../modules/hyprland/.luacheckrc
            ]
          );
        };
      }
      ''
        export HOME=$TMPDIR
        cp -r --no-preserve=mode "$tree" tree
        cd tree
        reports() {
          local mode=$1 language=$2 file=$3
          cat >"$file"
          if source-files "$mode" "$file" >report 2>&1; then
            echo "$mode accepts the violation in $file" >&2
            exit 1
          fi
          grep -Fx "==> $language" report || {
            cat report >&2
            exit 1
          }
        }
        reports check-format Nix layout.nix <<<'{a=1;}'
        reports check-format QML layout.qml <<<'Item{}'
        # ruff accepts this layout: only blank-lines.py reports it.
        reports check-format Python layout.py <<'EOF'
        import sys

        if sys.argv:
            print(1)
        print(2)
        EOF
        reports check-format Lua layout.lua <<<'local x=1'
        reports lint Nix unused.nix <<<'{ unused }: 1'
        reports lint Python unused.py <<<'import sys'
        reports lint Bash unquoted.sh <<<'#!/bin/bash
        rm $1'
        reports lint Lua undefined.lua <<<'print(undefined)'
        reports lint Luau undefined.luau <<<'print(undefined)'
        touch "$out"
      '';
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
