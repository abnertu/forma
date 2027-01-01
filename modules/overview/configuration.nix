# The configuration directory of the overview, as `quickshell -c overview` reads
# it: the QML files, and the values that Nix decides in settings.json.
{
  pkgs,
  # The program directory of the platform.
  bin,
  # desktop.overview.layout
  layout,
}:
pkgs.runCommand "quickshell-configuration"
  {
    settings = builtins.toJSON {
      inherit layout;
      noctalia = "${bin}/noctalia";
    };
    passAsFile = [ "settings" ];
  }
  ''
    mkdir "$out"
    cp -r ${./quickshell} "$out/overview"
    chmod u+w "$out/overview"
    cp "$settingsPath" "$out/overview/settings.json"
  ''
