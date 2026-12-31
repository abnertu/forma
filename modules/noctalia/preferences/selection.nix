# What noctalia-config reads of one home. `forma checkhealth` reads the same
# value, so the two cannot disagree. A home without the tool stays unevaluated.
{
  # The `user@host` name of the home.
  home,
  account,
  homeConfiguration,
}:
let
  inherit (homeConfiguration.config.workstation) noctalia;
  selected = noctalia.preferencesFile;
in
{
  inherit home;
  enabled = false;
}
// (
  if builtins.elem "noctalia-config" account.modules then
    {
      enabled = true;
      # Interpolation realizes each file without copying the source tree.
      baseline = "${noctalia.baselineFile}";
      snapshot = if selected == null then null else toString selected;
      snapshotFile = if selected == null then null else "${selected}";
    }
  else
    { }
)
