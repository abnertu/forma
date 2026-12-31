# Tests of the Quickshell overview's refresh and query logic.
{ pkgs, pythonTest }:
pythonTest "overview-refresh-tests" {
  file = "${./tests}/test_query.py";
  packages = [ pkgs.nodejs ];
  setup = "node ${./tests/test_refresh.js} ${./config/services/Refresh.js}";
  inputs = {
    services = ./config/services;
    runner = "${pkgs.qt6.qtdeclarative}/bin/qmltestrunner";
  };
}
