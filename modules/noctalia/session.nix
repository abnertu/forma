# Noctalia starts with the graphical session and owns the tray watcher.
{ lib, formaConfig, ... }:
{
  systemd.user.services.noctalia = {
    Unit = {
      Description = "Noctalia desktop shell";
      After = [ "graphical-session.target" ];
      PartOf = [ "graphical-session.target" ];
      ConditionEnvironment = [ "WAYLAND_DISPLAY" ];
      Wants = lib.optional formaConfig.programs.vicinae.enable "vicinae.service";
    };
    Service = {
      ExecStart = "${formaConfig.desktop.paths.bin}/noctalia";
      Restart = "on-failure";
      RestartSec = "2s";
      TimeoutStopSec = "5s";
      Slice = "session-graphical.slice";
    };
    Install.WantedBy = [ "graphical-session.target" ];
  };
}
