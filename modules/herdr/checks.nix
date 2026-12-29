# Test of the script that shares ctrl+h/j/k/l between Herdr and Neovim.
{ pkgs }:
pkgs.runCommand "herdr-focus-tests"
  {
    nativeBuildInputs = [
      pkgs.jq
      pkgs.python3
    ];
  }
  ''
    python ${./tests/test_focus.py} ${../../files/home/.config/herdr/focus.sh}
    touch "$out"
  ''
