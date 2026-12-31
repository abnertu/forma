# The systemd drop-ins of the system settings. `files` maps each name of
# dropins.nix to its text and leaves out an unmanaged one. `trimDropin` turns
# the catch-up of fstrim.timer off.
{ lib, config }:
let
  present = value: value != null;
  dropin =
    section: attrs:
    "[${section}]\n"
    + lib.concatStrings (
      lib.mapAttrsToList (key: value: "${key}=${toString value}\n") (lib.filterAttrs (_: present) attrs)
    );
  inherit (config) journal;
  unit = suffix: value: if value == null then null else "${toString value}${suffix}";
  # One renderer for each name of dropins.nix; null leaves it unmanaged.
  render = {
    timesyncd =
      if present config.timeSync then
        dropin "Time" (
          lib.optionalAttrs (config.timeSync.servers != [ ]) {
            NTP = lib.concatStringsSep " " config.timeSync.servers;
          }
        )
      else
        null;
    journald =
      if present journal then
        dropin "Journal" {
          Storage = journal.storage;
          SystemMaxUse = unit "M" journal.systemMaxUseMiB;
          SystemKeepFree = unit "M" journal.systemKeepFreeMiB;
          RuntimeMaxUse = unit "M" journal.runtimeMaxUseMiB;
          MaxRetentionSec = unit "day" journal.maxRetentionDays;
        }
      else
        null;
    logind =
      if present config.power then
        dropin "Login" {
          HandlePowerKey = config.power.powerKey;
          HandleLidSwitch = config.power.lidSwitch;
        }
      else
        null;
  };
  inherit (import ./dropins.nix) names;
  files =
    assert lib.assertMsg (
      lib.sort lib.lessThan (builtins.attrNames render) == lib.sort lib.lessThan names
    ) "system/render.nix renders exactly the drop-ins of system/dropins.nix";
    lib.filterAttrs (_: text: text != null) (lib.genAttrs names (name: render.${name}));
in
{
  inherit files;
  trimDropin = "[Timer]\nPersistent=false\n";
}
