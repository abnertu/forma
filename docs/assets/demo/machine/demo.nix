# One file and one service. Remove this module to withdraw both.
{
  environment.etc."forma-demo".text = "declared in demo.nix\n";
  systemd.services.forma-demo = {
    description = "Forma demo";
    serviceConfig.ExecStart = "/usr/bin/sleep infinity";
    wantedBy = [ "multi-user.target" ];
  };
}
