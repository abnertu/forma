# The system settings that the engine converges as ordinary resources: the
# systemd drop-ins with their units, and the time zone link. The system adapter
# checks them before core writes them. NixOS maps the same settings in
# platforms/nixos/settings.nix.
{ config, lib, ... }:
let
  settings = config.system.settings;
  managed = section: lib.mkIf (section != null);
  inherit
    (import ./render.nix {
      inherit lib;
      config = settings;
    })
    files
    trimDropin
    ;
  dropins = import ./dropins.nix;
  path = name: "systemd/${name}.conf.d/${dropins.file}";
  trimPath = "systemd/system/fstrim.timer.d/${dropins.file}";
in
{
  config = lib.mkIf (config.deployment.platform == "arch") {
    # The file name belongs to Forma, so a file that differs is an old one.
    environment.etc =
      lib.mapAttrs' (
        name: text:
        lib.nameValuePair (path name) {
          inherit text;
          adopt = true;
        }
      ) files
      // {
        ${trimPath} = managed settings.trim {
          text = trimDropin;
          adopt = true;
        };
        localtime = managed settings.timeZone {
          target = "/usr/share/zoneinfo/${settings.timeZone}";
          adopt = true;
        };
      };
    systemd.services = {
      systemd-timesyncd = managed settings.timeSync {
        package = "systemd";
        restartFiles = [ (path "timesyncd") ];
      };
      # journald and logind always run, so Forma never starts or stops them.
      systemd-journald = managed settings.journal {
        overrideStrategy = "asDropin";
        restartFiles = [ (path "journald") ];
      };
      # A restart of logind can end the sessions; a reload reads the drop-in.
      systemd-logind = managed settings.power {
        overrideStrategy = "asDropin";
        reloadFiles = [ (path "logind") ];
      };
    };
    systemd.timers.fstrim = managed settings.trim {
      package = "util-linux";
      restartFiles = [ trimPath ];
    };
  };
}
