# Default desktop configuration: the terminal, cava, toolkit theming that follows
# Noctalia's palette and Electron's Wayland flags.
# Sources are defaults: a machine's home module replaces one with its own.
{
  config,
  lib,
  formaConfig,
  ...
}:
let
  baseline = (import ../baseline.nix lib).value;
  sourceRoot = ../../files/home;
  directory = name: {
    source = baseline (sourceRoot + "/.config/${name}");
    recursive = baseline true;
  };
  file = name: { source = baseline (sourceRoot + "/.config/${name}"); };
  # Size 12 and weight Regular, in the QFont format of each Qt version. Qt 5
  # rejects the format of Qt 6.
  qtFontSuffix = {
    "5" = "12,-1,5,50,0,0,0,0,0,Regular";
    "6" = "12,-1,5,400,0,0,0,0,0,0,0,0,0,0,1,Regular,0,0";
  };
  # qt5ct and qt6ct need an absolute path to the palette Noctalia generates.
  qtConfig =
    version:
    let
      source = builtins.readFile (sourceRoot + "/.config/qt${version}ct/qt${version}ct.conf");
    in
    assert lib.assertMsg (lib.hasInfix "[Fonts]\n" source) "qt${version}ct.conf has no [Fonts] section";
    builtins.replaceStrings
      [ "@configHome@" "[Fonts]\n" ]
      [
        config.xdg.configHome
        "[Fonts]\ngeneral=\"${formaConfig.desktop.fonts.toolkit},${qtFontSuffix.${version}}\"\n"
      ]
      source;
in
{
  xdg.configFile = lib.genAttrs [ "cava" "ghostty" "gtk-3.0" "gtk-4.0" "swappy" ] directory // {
    "qt5ct/qt5ct.conf".text = baseline (qtConfig "5");
    "qt6ct/qt6ct.conf".text = baseline (qtConfig "6");
    "electron-flags.conf" = file "electron-flags.conf";
  };
}
