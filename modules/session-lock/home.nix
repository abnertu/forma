# The units that wait for the unlock, and the idle lock, of the deployment user.
# The idle lock runs the same program as the lock at
# the start, so a second locker never stacks on the first.
{
  config,
  lib,
  pkgs,
  formaConfig,
  ...
}:
let
  baseline = (import ../../lib/baseline.nix lib).tree;
  inherit (formaConfig.desktop) sessionLock paths;
  enable = active && sessionLock.idleTimeout != null;
  active = sessionLock.active && config.home.username == formaConfig.deployment.username;
  waitingUnits =
    lib.optional (
      formaConfig.programs.vesktop.enable
      && (formaConfig.users.users.${config.home.username}.modules.graphical-session.enable or false)
    ) "vesktop.service"
    ++ sessionLock.waitingUnits;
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

  # session-start creates the file and session-lock removes it. Without the
  # order after the target, the target would wait for these units, and Sunshine
  # for the target: nobody could unlock from a distance.
  xdg.configFile = lib.mkMerge [
    # Noctalia renders the file at each change of the theme.
    (lib.mkIf (active && sessionLock.themeActive) {
      "noctalia/nix-config-session-lock.toml" = baseline {
        text = ''
          [theme.templates.user.nix-config-session-lock]
          input_path = "${./theme.template}"
          output_path = "$XDG_STATE_HOME/nix-config/session-lock-theme"
        '';
      };
    })
    (lib.mkIf active (
      lib.listToAttrs (
        map (
          unit:
          lib.nameValuePair "systemd/user/${unit}.d/nix-config-unlock.conf" (baseline {
            text = ''
              [Unit]
              After=graphical-session.target

              [Service]
              TimeoutStartSec=infinity
              ExecStartPre=${paths.bin}/bash -c 'while [ -e "%t/nix-config-session-locked" ]; do ${paths.bin}/sleep 1; done'
            '';
          })
        ) waitingUnits
      )
    ))
  ];
}
