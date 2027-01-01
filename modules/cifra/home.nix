# Cifra in the home of the deployment user, whose session lock opens it: the
# commands, the user units and the D-Bus files.
{
  config,
  lib,
  formaConfig,
  ...
}:
let
  baseline = (import ../../lib/baseline.nix lib).tree;
  inherit (formaConfig.services) cifra;
  units = "${cifra.package}/lib/systemd/user";
  secrets = "dbus-1/services/org.freedesktop.secrets.service";
  link = source: baseline { inherit source; };
  mask = link (config.lib.file.mkOutOfStoreSymlink "/dev/null");
  # The package gnome-keyring can stay installed on Arch. Its D-Bus files start
  # its daemon for two more names, which Cifra does not serve.
  unserved = name: {
    "dbus-1/services/${name}.service" = baseline {
      text = ''
        [D-BUS Service]
        Name=${name}
        Exec=/bin/false
      '';
    };
  };
in
{
  config = lib.mkIf (cifra.active && config.home.username == formaConfig.deployment.username) {
    home.packages = [ cifra.package ];
    xdg.configFile = {
      "systemd/user/cifra.socket" = link "${units}/cifra.socket";
      "systemd/user/cifra.service" = link "${units}/cifra.service";
      "systemd/user/sockets.target.wants/cifra.socket" = link "${units}/cifra.socket";
      "systemd/user/gnome-keyring-daemon.socket" = mask;
      "systemd/user/gnome-keyring-daemon.service" = mask;
    };
    xdg.dataFile = {
      ${secrets} = link "${cifra.package}/share/${secrets}";
    }
    // unserved "org.gnome.keyring"
    // unserved "org.freedesktop.impl.portal.Secret";
  };
}
