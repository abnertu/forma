# The first generation of the NixOS lifecycle test: one of each native item.
{ lib, ... }:
{
  imports = [ ../../parity/first.nix ];
  packages.cups = { };
  packages.htop = { };
  users.groups.fixture-sys = { };
  users.systemUsers.fixture-sys = {
    group = "fixture-sys";
    description = "Fixture service";
  };
  systemd.services.fixture-hello = {
    description = "Fixture authored service";
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = "/run/current-system/sw/bin/true";
    };
    wantedBy = [ "multi-user.target" ];
  };
  systemd.units."cups.socket".package = "cups";
  systemd.services.cups = {
    overrideStrategy = "asDropin";
    serviceConfig.Environment = "FORMA_DROPIN=1";
  };
  environment.etc."forma-fixture/text.conf".text = "generation = 1\n";
  environment.etc."forma-fixture/source.conf".source = ./source.conf;
  environment.etc."forma-fixture/link".target = "/run/current-system";
  boot.kernel.sysctl."vm.swappiness" = 13;
  boot.kernelModules = lib.mkDefault [ "dummy" ];
  console.keymap = "de";
  services.timesyncd.servers = [ "time.example.org" ];
  services.journald.systemMaxUseMiB = 64;
  users.users.fixture.homeModules = [ ./home.nix ];
}
