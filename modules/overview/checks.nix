# Tests of the pure parts of the overview: its geometry, moves and search.
{ pkgs }:
pkgs.runCommand "overview-tests" { nativeBuildInputs = [ pkgs.nodejs ]; } ''
  node ${./tests/test_layout.js} ${./quickshell/Layout.js}
  node ${./tests/test_moves.js} ${./quickshell/Moves.js}
  node ${./tests/test_search.js} ${./quickshell/Search.js}
  touch "$out"
''
