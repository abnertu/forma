# Test of the script that shares ctrl+h/j/k/l between Herdr and Neovim.
{ pkgs, pythonTest }:
pythonTest "herdr-focus-tests" {
  file = ./tests/test_focus.py;
  packages = [ pkgs.jq ];
  inputs.script = ../../files/home/.config/herdr/focus.sh;
}
