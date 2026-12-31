# The systemd services that take a drop-in of the system settings, and its file
# name (system/runtime.py DROPIN_FILE). Each name is
# /etc/systemd/<name>.conf.d/<file>.
{
  names = [
    "timesyncd"
    "journald"
    "logind"
  ];
  file = "60-nix-config.conf";
}
