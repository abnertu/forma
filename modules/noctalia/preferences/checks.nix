# Tests of the noctalia-config sync logic.
{
  pkgs,
  adapterPython,
  pythonTest,
}:
let
  externalSnapshot =
    name:
    pkgs.writeText name ''
      [theme]
      mode = "dark"
    '';
in
pythonTest "noctalia-config-tests" {
  file = ./tests/test_sync.py;
  python = adapterPython;
  packages = [ pkgs.bash ];
  inputs = {
    sync = "${./.}/sync.py";
    externalFirst = externalSnapshot "external-first.toml";
    externalSecond = externalSnapshot "external-second.toml";
    procps = "${pkgs.procps}/bin";
  };
}
