# The container configuration with some declarations withdrawn: the
# container test deploys it after the full one and checks the host returns.
{ lib, ... }:
{
  systemd.services.forma-demo.enable = false;
  environment.etc."forma-container-blob.bin".enable = false;
  environment.etc."forma-container-link".enable = false;
  environment.etc."forma-container-adopted".enable = false;
  environment.etc."forma-container-svc.conf".enable = false;
  users.systemUsers = lib.mkForce { };
  users.groups = lib.mkForce { };
  services.journald.enable = false;
  networking.firewall.enable = false;
  boot.kernel.sysctl."net.ipv4.ip_forward" = lib.mkForce null;
}
