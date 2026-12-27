# Formatting check: nixfmt for Nix, ruff and blank-lines.py for Python, shfmt for
# shell.
{ lib, pkgs }:
let
  source = lib.fileset.toSource {
    root = ../.;
    fileset = lib.fileset.unions [
      ../.editorconfig
      ../flake.nix
      ../pyproject.toml
      ../lib
      ../profiles
      ../platforms
      ../modules
      ../checks
      (lib.fileset.fileFilter (file: file.hasExt "py") ../docs)
      ../roles
      ../scripts
      ../templates
    ];
  };
in
pkgs.runCommand "source-format-check"
  {
    nativeBuildInputs = [
      pkgs.nixfmt
      pkgs.python3
      pkgs.ruff
      pkgs.findutils
      pkgs.shfmt
    ];
  }
  ''
    find ${source} -name '*.nix' -print0 | xargs -0 nixfmt --check
    ruff check --no-cache ${source}
    ruff format --no-cache --check ${source}
    # ruff has no rule for the blank lines between blocks.
    python ${source}/scripts/blank-lines.py ${source}
    # shfmt takes its options from .editorconfig.
    cd ${source}
    find . \( -name '*.sh' -o -name '*.bash' \) -print0 | xargs -0 shfmt --diff
    touch "$out"
  ''
