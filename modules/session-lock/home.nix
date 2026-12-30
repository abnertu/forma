# The idle lock of the deployment user. It runs the same program as the lock at
# the start, so a second locker never stacks on the first.
{
  config,
  lib,
  pkgs,
  nacreConfig,
  ...
}:
let
  baseline = (import ../../lib/baseline.nix lib).tree;
  inherit (nacreConfig.desktop) sessionLock paths;
  enable =
    sessionLock.active
    && sessionLock.idleTimeout != null
    && config.home.username == nacreConfig.deployment.username;
  configuration = pkgs.writeText "hypridle.conf" ''
    listener {
        timeout = ${toString sessionLock.idleTimeout}
        on-timeout = /etc/nix-config/session-lock --reason idle
    }
  '';
in
{
  systemd.user.services.hypridle = lib.mkIf enable (baseline {
    Unit = {
      Description = "Idle lock of the Hyprland session";
      After = [ "graphical-session.target" ];
      PartOf = [ "graphical-session.target" ];
      ConditionEnvironment = [ "WAYLAND_DISPLAY" ];
    };
    Service = {
      ExecStart = "${paths.bin}/hypridle --config ${configuration}";
      Restart = "on-failure";
      RestartSec = "2s";
      # A restart of hypridle must not end the locker that it started.
      KillMode = "process";
      Slice = "session.slice";
    };
    Install.WantedBy = [ "graphical-session.target" ];
  });
}
