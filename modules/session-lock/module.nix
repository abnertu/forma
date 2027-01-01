# The session lock: tty1 starts the compositor locked, and hyprlock asks for the
# password of the account. Hyprland's own lock holds while no locker runs.
{
  config,
  options,
  lib,
  pkgs,
  ...
}:
let
  inherit (lib) mkOption types;
  baseline = (import ../../lib/baseline.nix lib).value;
  cfg = config.desktop.sessionLock;
  inherit (cfg) appearance;
  inherit (config.deployment) username;
  inherit (config.desktop.paths) bin;
  sunshine = config.programs.sunshine;
  keyring = config.services.gnomeKeyring;
  inherit (config.services) cifra;
  colorOptions = options.desktop.sessionLock.appearance.colors;
  nixos = config.deployment.platform == "nixos";
  enabledByDefault = description: lib.mkEnableOption description // { default = true; };
  # A path literal of the flake, or a store path. A path in a home could be
  # absent at the lock.
  flakePath = types.addCheck types.path (
    path: builtins.isPath path || lib.hasPrefix "${builtins.storeDir}/" "${path}"
  );
  python = if nixos then "${pkgs.python3}/bin/python3" else "${bin}/python3";
  # The first line creates a missing keyring. gnome-keyring 51 never publishes
  # that one on the bus when its service ran before, so the second line ends the
  # service then. The third line opens the keyring in the new service.
  keyringLines = lib.concatStringsSep "\n" [
    "auth     optional   ${keyring.pamModule}"
    "auth     optional   pam_exec.so quiet /etc/nix-config/session-lock --publish-keyring"
    "auth     optional   ${keyring.pamModule} auto_start"
  ];
  # hyprlock tells the format of an image by its extension.
  wallpaperName = "nix-config/lock-wallpaper.${lib.last (lib.splitString "." "${appearance.wallpaper}")}";
  look =
    if cfg.configFile != null then
      "source = /etc/nix-config/hyprlock-look.conf\n"
    else
      import ./hyprlock.nix {
        inherit lib;
        inherit (appearance) colors clockFormat show;
        explicitColors = lib.filterAttrs (
          name: _: colorOptions.${name}.highestPrio < (lib.mkOptionDefault null).priority
        ) appearance.colors;
        # session-lock writes it before each start of hyprlock.
        themeFile = if cfg.themeActive then "$XDG_RUNTIME_DIR/session-lock-theme.conf" else null;
        wallpaper = if appearance.wallpaper == null then null else "/etc/${wallpaperName}";
        font = if config.desktop.fonts.interface != null then config.desktop.fonts.interface else "Sans";
        account = "${username}@${config.networking.hostname.name}";
        locker = "/etc/nix-config/session-lock";
        sunshinePort = if sunshine.active then sunshine.port else null;
      };
in
{
  options.desktop.sessionLock = {
    enable = mkOption {
      type = types.bool;
      default = config.packages.hyprlock.enable or true;
      defaultText = lib.literalExpression "true while packages.hyprlock is not withdrawn";
      description = "Whether the desktop session of the deployment user starts locked. An account without a password starts unlocked.";
    };
    idleTimeout = mkOption {
      type = types.nullOr types.ints.positive;
      default = null;
      example = 600;
      description = "Seconds without input until the session locks. `null` never locks an idle session.";
    };
    waitingUnits = mkOption {
      type = types.listOf (types.strMatching "[^/[:space:]]+\\.service");
      default = [ ];
      example = [ "app-nm\\x2dapplet@autostart.service" ];
      description = "User services that start after the first unlock of a session. A program that asks for a secret before that leaves a dialog open. Vesktop always waits.";
    };
    configFile = mkOption {
      type = types.nullOr flakePath;
      default = null;
      example = lib.literalExpression "./hyprlock.conf";
      description = "hyprlock configuration that replaces the generated look. Forma still sets the PAM service. The options under `appearance` then have no effect.";
    };
    appearance = {
      followTheme = mkOption {
        type = types.bool;
        default = true;
        description = "Whether the lock screen takes its colors from the current Noctalia theme. A color that you set under `colors` wins, and `colors.warning` never follows the theme. Without a theme, all colors come from `colors`.";
      };
      colors =
        lib.mapAttrs
          (
            _: color:
            mkOption {
              type = types.strMatching "[0-9a-fA-F]{6}";
              inherit (color) default;
              description = "${color.description}, as `rrggbb`.";
            }
          )
          {
            background = {
              default = "1a1b26";
              description = "Color behind all elements";
            };
            surface = {
              default = "24283b";
              description = "Fill color of the password field";
            };
            text = {
              default = "c0caf5";
              description = "Text color";
            };
            accent = {
              default = "7aa2f7";
              description = "Color of the field outline, the caret and the Moonlight dot";
            };
            accent2 = {
              default = "bb9af7";
              description = "Outline color while the password is checked";
            };
            warning = {
              default = "e0af68";
              description = "Color for Caps Lock and failed services";
            };
            error = {
              default = "f7768e";
              description = "Color for a wrong password and a missing network";
            };
          };
      wallpaper = mkOption {
        type = types.nullOr flakePath;
        default = null;
        example = lib.literalExpression "./lock.png";
        description = "Image behind the lock screen. `null` shows the background color.";
      };
      clockFormat = mkOption {
        # The text stands in single quotes in a command that hyprlang reads first.
        type = types.strMatching "[^'\"#$\\\\<&[:cntrl:]]+";
        default = "%H:%M";
        example = "%-I:%M %p";
        description = "Format of the clock, as for `date`.";
      };
      show = {
        session = enabledByDefault "the line with the desktop and its session manager";
        system = enabledByDefault "the line with the uptime and the kernel version";
        notices = enabledByDefault "the notices about a missing network and failed services";
        remote = enabledByDefault "the notice about a connected Moonlight client";
      };
    };
    themeActive = mkOption {
      type = types.bool;
      readOnly = true;
      internal = true;
      default =
        cfg.active
        && appearance.followTheme
        && cfg.configFile == null
        && (config.users.users.${username}.modules.graphical-session.enable or false);
      description = "Whether the lock screen takes its colors from Noctalia.";
    };
    active = mkOption {
      type = types.bool;
      readOnly = true;
      internal = true;
      default =
        config.desktop.enable
        && cfg.enable
        && (config.users.users.${username}.modules.hyprland.enable or false);
      description = "Whether the session of the deployment user starts locked.";
    };
  };

  config = {
    packageInventory.session-lock = {
      enable = cfg.active;
      required = [ "hyprlock" ] ++ lib.optional (cfg.idleTimeout != null) "hypridle";
    };
    # All parts are system files of one deployment stage. A failed activation of
    # the home cannot leave a locked compositor without its locker.
    environment.etc = lib.mkIf cfg.active (
      {
        # `requisite` ends the stack at a wrong password. `login` is not included,
        # because its pam_faillock would lock the account, also for the right
        # password in Moonlight and for sudo. pam_unix delays each failure.
        # With `required`, a wrong password would create a keyring.
        "pam.d/nix-config-session-lock".text = baseline ''
          #%PAM-1.0
          auth     requisite  pam_unix.so
          ${lib.optionalString keyring.active keyringLines}${lib.optionalString cifra.active cifra.pamLock}
          account  required   pam_unix.so
        '';
        "nix-config/session-start" = {
          mode = "0755";
          text = baseline "#!${bin}/bash\n${builtins.readFile ./session-start.sh}";
        };
        "nix-config/session-lock" = {
          mode = "0755";
          text = baseline "#!${python} -I\n${builtins.readFile ./session_lock.py}";
        };
        # The PAM service comes last, so it wins over one in a sourced file.
        "nix-config/hyprlock.conf".text = baseline ''
          ${look}
          auth {
              pam:enabled = true
              pam:module = nix-config-session-lock
          }
        '';
      }
      // lib.optionalAttrs (cfg.configFile != null) {
        "nix-config/hyprlock-look.conf".source = baseline cfg.configFile;
      }
      // lib.optionalAttrs (cfg.configFile == null && appearance.wallpaper != null) {
        ${wallpaperName}.source = baseline appearance.wallpaper;
      }
    );
  };
}
